"""Toolbar icon: the outline from the listing icon, being drawn with a pen (an idea by A16D).

    python listing/make_tool_icon.py        -> tool_icon.dat (ships with the add-on)

The format is the one Blender's own tool icons use: triangles on a 256 x 256 grid (y up), with a
colour for each corner.
"""
import math
import os

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tool_icon.dat")

WHITE, DARK = (229, 229, 229, 255), (40, 40, 40, 255)   # as in Blender's own tool icons
ORANGE, FILL, BLUE = (255, 158, 38, 255), (205, 105, 28, 255), (110, 185, 255, 255)

triangles = []  # drawn in order, later ones on top


def shape(points, colour):
    """A filled shape (any its middle can see all of)."""
    mid = tuple(sum(p[k] for p in points) / len(points) for k in (0, 1))
    for i, p in enumerate(points):
        triangles.append(((mid, p, points[(i + 1) % len(points)]), colour))


def dot(centre, radius, colour, sides=16):
    turn = [math.tau * k / sides for k in range(sides)]
    shape([(centre[0] + radius * math.cos(a), centre[1] + radius * math.sin(a)) for a in turn], colour)


def line(points, width, colour, closed=False):
    for i in range(len(points) if closed else len(points) - 1):
        (ax, ay), (bx, by) = points[i], points[(i + 1) % len(points)]
        d = math.hypot(bx - ax, by - ay)
        ox, oy = -(by - ay) / d * width / 2, (bx - ax) / d * width / 2
        shape([(ax + ox, ay + oy), (ax - ox, ay - oy), (bx - ox, by - oy), (bx + ox, by + oy)], colour)
        dot(points[i], width / 2, colour, 8)


def curve(a, h1, h2, b, steps=7):
    """The points of a bezier from a up to b (without b)."""
    out = []
    for k in range(steps):
        t = k / steps
        w = ((1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3)
        out.append(tuple(sum(m * p[i] for m, p in zip(w, (a, h1, h2, b), strict=True)) for i in (0, 1)))
    return out


def pen(tip, angle, size):
    c, s = math.cos(angle) * size, math.sin(angle) * size

    def at(x, y):
        return tip[0] + x * c - y * s, tip[1] + x * s + y * c
    shape([at(0, 0), at(34, -20), at(62, -15), at(62, 15), at(34, 20)], WHITE)
    shape([at(69, -15), at(86, -15), at(86, 15), at(69, 15)], WHITE)
    dot(at(37, 0), 6.5 * size, DARK)
    line([at(6, 0), at(37, 0)], 4 * size, DARK)


def main():
    a, b, c, d = (86, 128), (194, 122), (162, 30), (26, 62)
    ring = (curve(a, (118, 147), (160, 146), b) + curve(b, (202, 84), (190, 48), c)
            + curve(c, (118, 36), (70, 48), d) + curve(d, (42, 88), (62, 112), a))
    shape(ring, FILL)
    line(ring, 13, ORANGE, closed=True)
    handle = ((167, 160), (221, 84))
    line(handle, 9, BLUE)
    for p in handle:
        dot(p, 12, BLUE)
    for p in (a, b, c, d):
        dot(p, 15, WHITE)
    pen((91, 141), math.radians(50), 1.28)

    places, colours = bytearray(), bytearray()
    for corners, colour in triangles:
        for p in corners:
            places += bytes(max(0, min(255, round(v))) for v in p)
            colours += bytes(colour)
    with open(OUT, "wb") as f:
        f.write(b"VCO\0" + bytes((255, 255, 0, 0)) + places + colours)
    print(f"{os.path.basename(OUT)}: {len(triangles)} triangles, {os.path.getsize(OUT)} bytes")


if __name__ == "__main__":
    main()
