"""The cherry bonsai and its pot. The tree is designed as vector limbs and foliage pads (one of a
few classic bonsai styles), fitted to its box, then painted as shaded pixels: two per terminal
cell, top and bottom (the scene draws them with ▄). Everything is lit from the upper left, where
the sun sits."""
import math, random

from art import mix

_L = (-0.62, -0.58, 0.53)                     # toward the light: left, up, out of the screen
_N = math.sqrt(sum(v * v for v in _L))
LX, LY, LZ = (v / _N for v in _L)
WOOD, BLOOM = 0, 1
BUD = 0.3                                     # seconds a blossom shows as a deep-pink bud
STYLES = ("moyogi", "moyogi", "shakan", "hokidachi", "sokan")   # informal upright, slanting, broom, twin
GLAZES = (((52, 76, 136), True), ((122, 160, 142), True), ((214, 202, 178), True), ((62, 88, 82), True),
          ((112, 72, 54), False), ((150, 80, 58), False), ((84, 86, 96), False))
POT_SHAPES = ("rect", "oval", "drum", "taper")
SOIL, MOSS, PEBBLE = (58, 44, 34), ((88, 120, 56), (116, 148, 70), (148, 176, 90)), (146, 136, 124)


class Limb:
    __slots__ = ("pts", "t0", "speed", "z")

    def __init__(self, pts, t0, speed, z=0.0):
        self.pts, self.t0, self.speed, self.z = pts, t0, speed, z     # pts: (x, y, radius), y up


class Pad:
    __slots__ = ("x", "y", "w", "h", "z", "t")

    def __init__(self, x, y, w, h, z, t):
        self.x, self.y, self.w, self.h, self.z, self.t = x, y, w, h, z, t


def walk(x, y, a0, a1, length, r0, r1, rng, gnarl=0.16):
    """A limb that sets off at angle a0 and bends toward a1, with a little wobble."""
    n = max(2, int(length / 0.7))
    step, w1, w2 = length / n, rng.uniform(0, 6.3), rng.uniform(0, 6.3)
    pts = []
    for i in range(n + 1):
        u = i / n
        pts.append((x, y, r0 + (r1 - r0) * u))
        a = a0 + (a1 - a0) * u + gnarl * (math.sin(u * 6.5 + w1) + 0.5 * math.sin(u * 13 + w2))
        x, y = x + math.cos(a) * step, y + math.sin(a) * step
    return pts


def arc(pts):
    acc, out = 0.0, [0.0]
    for (x0, y0, _), (x1, y1, _) in zip(pts, pts[1:]):
        acc += math.hypot(x1 - x0, y1 - y0)
        out.append(acc)
    return out


def design(rng, Wb, Hb, style):
    """Lay out one tree in tree space (origin at the base of the trunk, y up)."""
    s = rng.choice((-1, 1))
    v = Hb / 1.7                                                # growth speed, px per second
    r0 = max(1.0, Wb * rng.uniform(0.036, 0.046))
    k = max(2, min(6, round(Hb / 16)))
    limbs, pads = [], []

    def trunk(ctrl, rb, t0=0.0):
        n = max(8, int(abs(ctrl[3][1]) * 1.4))
        pts = []
        for i in range(n + 1):
            t = i / n
            u = 1 - t
            w = (u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t)
            pts.append((sum(a * c[0] for a, c in zip(w, ctrl)), sum(a * c[1] for a, c in zip(w, ctrl)), 0.0))
        lens = arc(pts)
        pts = [(x, y, rb * (1 - 0.7 * i / n) * (1 + 0.75 * math.exp(-a / (rb * 1.1))))
               for i, ((x, y, _), a) in enumerate(zip(pts, lens))]
        limbs.append(Limb(pts, t0, v))
        return pts, lens

    def branch(x, y, a0, a1, length, rb0, rb1, t0, gnarl=0.16):
        pts = walk(x, y, a0, a1, length, rb0, rb1, rng, gnarl)
        limbs.append(Limb(pts, t0, v * 0.9))
        return pts, t0 + length / (v * 0.9)

    def pad(x, y, w, h, t, back=False):
        pads.append(Pad(x, y, w, h, -(2.5 * r0 + h) if back else 0.0, t))

    def tiers(pts, lens, t0, side, n, lo, hi):
        """Primary branches up the trunk, alternating sides, each ending in a foliage pad."""
        last = len(pts) - 1
        for j in range(n):
            u = lo + (hi - lo) * (j + rng.uniform(0.25, 0.75)) / n
            i = int(u * last)
            x, y, rt = pts[i]
            tb, rel = t0 + lens[i] / v, (u - lo) / max(0.01, hi - lo)
            L = max(4.0, (Wb * 0.5 - side * x) * rng.uniform(0.55, 0.75) * (1 - 0.4 * rel))
            a0 = rng.uniform(-0.15, 0.2) + 0.25 * rel
            a1 = a0 + rng.uniform(0.2, 0.5)
            if side < 0:
                a0, a1 = math.pi - a0, math.pi - a1
            bp, tt = branch(x, y, a0, a1, L, rt * rng.uniform(0.5, 0.62), max(0.5, rt * 0.18), tb)
            w = min(Wb * 0.42, max(5.0, L * rng.uniform(0.92, 1.15)))
            pad(bp[-1][0] + side * w * 0.08, bp[-1][1] + w * 0.1, w, w * rng.uniform(0.36, 0.44), tt,
                back=rng.random() < 0.15)
            if L > 9:                                           # secondary shoots rising off the branch
                for _ in range(rng.randint(1, 2)):
                    q = int((len(bp) - 1) * rng.uniform(0.4, 0.72))
                    a = math.pi / 2 - side * rng.uniform(0.3, 0.75)
                    sp, st = branch(bp[q][0], bp[q][1], a - side * 0.3, a, L * rng.uniform(0.28, 0.42),
                                    bp[q][2] * 0.7, 0.5, tb + q / (len(bp) - 1) * (tt - tb))
                    sw = max(4.0, L * rng.uniform(0.52, 0.7))
                    pad(sp[-1][0], sp[-1][1] + sw * 0.08, sw, sw * rng.uniform(0.38, 0.46), st,
                        back=rng.random() < 0.4)
            side = -side

    def crown(x, y, rt, t, scale=1.0):
        w = Wb * rng.uniform(0.3, 0.38) * scale
        pad(x, y + w * 0.16, w, w * rng.uniform(0.44, 0.52), t)
        for side in (-1, 1):
            if rng.random() < 0.85:
                a = math.pi / 2 - side * rng.uniform(0.5, 0.9)
                bp, tt = branch(x, y - rt, a, a + side * 0.15, Wb * rng.uniform(0.08, 0.13) * scale,
                                rt * 0.6, 0.5, max(0.0, t - 0.2))
                sw = Wb * rng.uniform(0.18, 0.24) * scale
                pad(bp[-1][0], bp[-1][1] + sw * 0.1, sw, sw * 0.45, tt)

    Ht = Hb * rng.uniform(0.56, 0.64)
    if style in ("moyogi", "sokan"):
        off = s * r0 * 0.4 if style == "sokan" else 0.0
        mild = 0.7 if style == "sokan" else 1.0
        pts, lens = trunk([(off, 0), (off + s * Wb * rng.uniform(0.17, 0.25) * mild, Ht * 0.3),
                           (-s * Wb * rng.uniform(0.12, 0.2) * mild, Ht * 0.64),
                           (s * Wb * rng.uniform(-0.01, 0.05), Ht)], r0)
        tiers(pts, lens, 0.0, s, k - (style == "sokan"), 0.34, 0.84)
        crown(*pts[-1], lens[-1] / v)
        if style == "sokan":                                    # a younger second trunk
            H2 = Ht * rng.uniform(0.62, 0.75)
            p2, l2 = trunk([(-s * r0 * 0.5, 0), (-s * Wb * 0.06, H2 * 0.3), (-s * Wb * 0.13, H2 * 0.65),
                            (-s * Wb * rng.uniform(0.15, 0.2), H2)], r0 * 0.68)
            tiers(p2, l2, 0.0, -s, 2, 0.45, 0.85)
            crown(*p2[-1], l2[-1] / v, 0.75)
    elif style == "shakan":
        pts, lens = trunk([(0, 0), (s * Wb * 0.03, Ht * 0.3), (s * Wb * 0.12, Ht * 0.62),
                           (s * Wb * rng.uniform(0.17, 0.23), Ht * 0.93)], r0)
        tiers(pts, lens, 0.0, -s, k, 0.3, 0.82)
        crown(*pts[-1], lens[-1] / v)
    else:                                                       # hokidachi: a broom of limbs, one dome
        Ht = Hb * rng.uniform(0.26, 0.32)
        pts, lens = trunk([(0, 0), (s * Wb * 0.01, Ht * 0.35), (-s * Wb * 0.015, Ht * 0.7),
                           (s * Wb * 0.01, Ht)], r0)
        x, y, rt = pts[-1]
        t = lens[-1] / v
        n = rng.randint(5, 7)
        for j in range(n):
            a = 0.45 + (math.pi - 0.9) * j / (n - 1) + rng.uniform(-0.12, 0.12)
            L = Wb * rng.uniform(0.24, 0.3) * (0.75 + 0.4 * math.sin(a))
            bp, tt = branch(x, y - rt * 0.5, a, a + (math.pi / 2 - a) * 0.35, L, rt * 0.55, 0.5, t)
            w = Wb * rng.uniform(0.2, 0.26)
            pad(bp[-1][0], bp[-1][1] + w * 0.1, w, w * 0.44, tt, back=rng.random() < 0.25)
        w = Wb * rng.uniform(0.5, 0.58)
        pad(x, y + Hb * 0.24, w, w * 0.5, t + 0.3, back=True)
    for side in (-1, 1):                                        # surface roots gripping the soil
        for _ in range(rng.randint(1, 2)):
            a = -rng.uniform(0.05, 0.3)
            a = math.pi - a if side < 0 else a
            limbs.append(Limb(walk(side * r0 * 0.5, rng.uniform(0.6, 1.4), a, a, r0 * rng.uniform(1.6, 3.0),
                                   r0 * 0.5, 0.5, rng, 0.05), 0.0, v * 0.6, -0.4))
    return limbs, pads


def fit(limbs, pads, Wb, Hb):
    """Scale the design so the canopy fills its box without spilling out."""
    xs, top = [0.0], 1.0
    for limb in limbs:
        for x, y, r in limb.pts:
            xs += (x - r, x + r)
            top = max(top, y + r)
    for p in pads:
        xs += (p.x - p.w / 2, p.x + p.w / 2)
        top = max(top, p.y + p.h / 2)
    k = min(1.3, (Wb / 2 - 1) / max(1.0, -min(xs), max(xs)), (Hb - 1) / top)
    rk = math.sqrt(k)
    for limb in limbs:
        limb.pts = [(x * k, y * k, max(0.5, r * rk)) for x, y, r in limb.pts]
    for p in pads:
        p.x, p.y, p.w, p.h, p.z = p.x * k, p.y * k, p.w * k, p.h * k, p.z * k


def score(pads, Wb):
    """Prefer balanced, wide canopies whose pads don't pile up on each other."""
    mass = sum(p.w * p.h for p in pads) or 1.0
    cm = sum(p.x * p.w * p.h for p in pads) / mass
    spread = max(p.x + p.w / 2 for p in pads) - min(p.x - p.w / 2 for p in pads)
    pen = 0.0
    for i, a in enumerate(pads):
        for b in pads[i + 1:]:
            d, lim = math.hypot(a.x - b.x, (a.y - b.y) * 1.6), (a.w + b.w) * 0.22
            pen += max(0.0, 1 - d / lim)
    return -3 * abs(cm) / Wb + spread / Wb - 0.25 * pen


def paint_tree(limbs, pads, rng, X0, Y0, xlo, xhi, ytop):
    """Rasterise to {(X, Y): (t, kind, tone)} in screen pixels, Y down, Y0 = the soil line.
    A z-buffer lets back pads sit behind the trunk and front pads in front of it."""
    buf = {}
    for limb in limbs:
        pts = [(X0 + x, Y0 - y, r) for x, y, r in limb.pts]
        acc, n = 0.0, len(pts)
        for i, (sx, sy, r) in enumerate(pts):
            if i:
                acc += math.hypot(sx - pts[i - 1][0], sy - pts[i - 1][1])
            a, b = pts[min(i + 1, n - 1)], pts[max(i - 1, 0)]
            ex, ey = a[0] - b[0], a[1] - b[1]
            el = math.hypot(ex, ey) or 1.0
            px, py, t, R = -ey / el, ex / el, limb.t0 + acc / limb.speed, r + 0.35
            for Y in range(max(ytop, math.floor(sy - R)), min(Y0, math.ceil(sy + R)) + 1):
                dy = Y - sy
                for X in range(max(xlo, math.floor(sx - R)), min(xhi, math.ceil(sx + R)) + 1):
                    dx = X - sx
                    d2 = dx * dx + dy * dy
                    if d2 > R * R:
                        continue
                    z = limb.z + math.sqrt(max(0.0, r * r - d2))
                    old = buf.get((X, Y))
                    if old is None or z > old[0]:
                        u = max(-1.0, min(1.0, (dx * px + dy * py) / max(r, 0.6)))
                        buf[(X, Y)] = (z, t, WOOD, u, px, py, acc, r)
    for pi, p in enumerate(pads):
        cx, cy, hw, hh = X0 + p.x, Y0 - p.y, p.w / 2, p.h / 2
        n = max(3, int(p.w * p.h / 22))
        spheres = []
        for i in range(n + max(2, int(p.w / 5))):
            r = max(1.4, p.h * rng.uniform(0.24, 0.38))
            if i < n:                                           # fill the dome...
                while True:
                    ex, ey = rng.uniform(-1, 1), rng.uniform(-0.45, 1)
                    if ex * ex + ey * ey <= 1:
                        break
            else:                                               # ...and bump up its top edge
                ex = rng.uniform(-0.85, 0.85)
                ey = math.sqrt(1 - ex * ex)
            spheres.append((cx + ex * max(0.0, hw - r * 0.7), cy - ey * max(0.0, hh - r * 0.7), r,
                            p.z + (1 - ex * ex) * p.h * 0.3))
        for sx, sy, r, zc in spheres:
            for Y in range(max(ytop, int(sy - r) - 1), min(Y0 - 1, int(sy + r) + 1) + 1):
                dy = Y - sy
                for X in range(max(xlo, int(sx - r) - 1), min(xhi, int(sx + r) + 1) + 1):
                    dx = X - sx
                    d2 = dx * dx + dy * dy
                    if d2 > r * r:
                        continue
                    hz = math.sqrt(r * r - d2)
                    old = buf.get((X, Y))
                    if old is None or zc + hz > old[0]:
                        buf[(X, Y)] = (zc + hz, 0.0, BLOOM, dx / r, dy / r, hz / r, pi)
    out = {}
    for (X, Y), v in buf.items():
        if v[2] == WOOD:
            _, t, _, u, px, py, acc, r = v
            lum = 0.52 + 0.5 * (px * u * LX + py * u * LY + math.sqrt(max(0.0, 1 - u * u)) * LZ)
            tone = min(4, max(0, int((1 - lum) * 5)))
            if r >= 1.6:                                        # cherry bark: dark rim, pale lenticels
                if abs(u) > 0.82:
                    tone = max(tone, 3)
                elif r < 3.6 and int(acc + 0.5) % 6 == 0 and abs(u) < 0.55 and rng.random() < 0.6:
                    tone = 5
                elif rng.random() < 0.05:
                    tone = min(4, tone + 1)
            out[(X, Y)] = (t, WOOD, tone)
        else:
            _, _, _, nx, ny, nz, pi = v
            p = pads[pi]
            cx, cy, hw, hh = X0 + p.x, Y0 - p.y, p.w / 2, p.h / 2
            rel = (Y - (cy - hh)) / max(1.0, p.h)              # 0 at the pad's top .. 1 at its bottom
            lum = (0.44 + 0.5 * (nx * LX + ny * LY + nz * LZ) - 0.3 * max(0.0, rel - 0.35)
                   - (0.18 if p.z < 0 else 0.0) + rng.uniform(-0.04, 0.04))
            tone = min(6, max(0, int((1 - lum) * 7)))
            q = rng.random()
            if q < 0.04 and lum > 0.5:                          # single blossoms catching the light
                tone = max(0, tone - 2)
            elif q > 0.97:                                     # little gaps between blossoms
                tone = min(6, tone + 2)
            dist = min(1.0, math.hypot((X - cx) / max(1.0, hw), (Y - cy) / max(1.0, hh)))
            out[(X, Y)] = (p.t + 0.08 + 0.5 * dist + rng.random() * 0.3, BLOOM, tone)
    blooms = [k for k, v in out.items() if v[1] == BLOOM]
    for X, Y in blooms:                                         # shaded undersides, bright top rims
        t, kind, tone = out[(X, Y)]
        below, above = out.get((X, Y + 1)), out.get((X, Y - 1))
        if below is None or below[1] == WOOD:
            tone = min(6, tone + 1)
        elif above is None:
            tone = max(0, tone - 1)
        out[(X, Y)] = (t, kind, tone)
    for X, Y in blooms:                                         # loose blossoms soften the silhouette
        if rng.random() < 0.09:
            dx, dy = rng.choice(((1, 0), (-1, 0), (0, -1), (0, 1)))
            k = (X + dx, Y + dy)
            if k not in out and xlo <= k[0] <= xhi and ytop <= k[1] < Y0:
                t, _, tone = out[(X, Y)]
                out[k] = (t + 0.15, BLOOM, tone)
    return out


def make_pot(rng, cx, half, Ytop, Ybot, W):
    """A glazed or unglazed bonsai pot from the soil line Ytop down to its feet on pixel row Ybot.
    Values are colours, or a float: how much to darken what's underneath (the cast shadow)."""
    shape = rng.choice(POT_SHAPES)
    base, gloss = rng.choice(GLAZES)
    tones = [mix(base, (255, 250, 240), 0.5), mix(base, (255, 250, 240), 0.22), base,
             mix(base, (0, 0, 0), 0.3), mix(base, (0, 0, 0), 0.55)]
    px, L, R, nb = {}, cx - half, cx + half, Ybot - Ytop - 2

    def put(X, Y, c):
        if 0 <= X < W:
            px[(X, Y)] = c

    for X in range(L + 1, R):                                   # soil, moss and a pebble or two
        put(X, Ytop, PEBBLE if rng.random() < 0.04 else mix(SOIL, (0, 0, 0), rng.uniform(0, 0.3)))
    for _ in range(rng.randint(2, 4)):
        a, n = rng.randint(L + 1, max(L + 1, R - 4)), rng.randint(3, max(3, half // 2))
        for X in range(a, min(R, a + n)):
            put(X, Ytop, rng.choice(MOSS))
            if a < X < a + n - 1 and rng.random() < 0.45:
                put(X, Ytop - 1, rng.choice(MOSS[1:]))
    put(L, Ytop, tones[1])
    put(R, Ytop, tones[2])
    lip = 1 if shape in ("rect", "taper") else 0
    for X in range(L - lip, R + lip + 1):                       # the lip, lit from the left
        put(X, Ytop + 1, mix(tones[0], tones[2], (X - L + lip) / max(1, R - L + 2 * lip)))
    hw = half
    for j in range(nb):
        v, Y = j / max(1, nb - 1), Ytop + 2 + j
        hw = half * (1 - 0.14 * v if shape == "taper" else math.sqrt(1 - (v * 0.62) ** 2) if shape == "oval"
                     else 0.95 + 0.07 * math.sin(math.pi * v) if shape == "drum" else 1.0)
        n = round(hw)
        for X in range(cx - n, cx + n + 1):
            k = (X - cx) / max(1.0, hw)
            lum = 0.6 - 0.42 * k - (0.25 if j == nb - 1 else 0.0)
            c = tones[min(4, max(1, 1 + int((1 - lum) * 3.4)))]
            if j == 0:                                          # shadow under the lip
                c = mix(c, (0, 0, 0), 0.18)
            if gloss and -0.62 <= k <= -0.42 and 0 < j < nb - 1:
                c = tones[0]                                    # glaze highlight
            if shape == "drum" and j in (1, nb - 2) and (X - cx) % 3 == 0 and abs(X - cx) < n - 1:
                c = tones[0]                                    # drum studs
            put(X, Y, c)
    n, fw = round(hw), max(2, round(half * 0.16))
    for X in range(cx - n, cx + n + 1):                         # feet, and the shadow they stand in
        foot = X <= cx - n + fw or X >= cx + n - fw
        put(X, Ybot, tones[4] if foot and abs(X - cx) < n else 0.55)
    for X in range(cx - n, cx + n + 4):
        put(X, Ybot + 1, 0.32 if X <= cx + n else 0.32 - 0.07 * (X - cx - n))
    return px


def to_cells(px):
    """{(X, Y): v} pixels -> [(x, y, top, bottom)] terminal cells."""
    cells = {}
    for (X, Y), v in px.items():
        cells.setdefault((X, Y >> 1), [None, None])[Y & 1] = v
    return [(x, y, a, b) for (x, y), (a, b) in cells.items()]


class Tree:
    def __init__(self, W, soil, bx, TW, TH, deck_top, rng, scale=1.0):
        """`scale` < 1: the same tree, younger. It's designed at full size (so it's the same shape
        at every age), then drawn smaller (the growing garden, garden.py)."""
        Wb, Hb = TW, 2 * TH
        best, style = None, rng.choice(STYLES)                 # vary the style; polish within it
        for _ in range(6):
            sd = rng.random()
            r = random.Random(sd)
            limbs, pads = design(r, Wb, Hb, style)
            fit(limbs, pads, Wb, Hb)
            s = score(pads, Wb)
            if best is None or s > best[0]:
                best = (s, style, limbs, pads, r, sd)
        _, self.style, limbs, pads, r, sd = best
        if scale != 1.0:
            for lb in limbs:
                lb.pts = [(x * scale, y * scale, rad * scale) for x, y, rad in lb.pts]
            for p in pads:
                p.x, p.y, p.w, p.h = p.x * scale, p.y * scale, p.w * scale, p.h * scale
            Wb, Hb = Wb * scale, Hb * scale
        Y0 = 2 * soil
        px = paint_tree(limbs, pads, r, bx, Y0, 0, W - 1, max(0, Y0 - Hb - 2))
        self.cells = to_cells(px)
        self.t_end = max(v[0] for v in px.values()) + BUD
        self.blooms = sorted((v[0], X, Y >> 1) for (X, Y), v in px.items() if v[1] == BLOOM)
        self.btimes = [b[0] for b in self.blooms]
        # the pot sits off-centre, under the heavier side of the canopy, as bonsai are planted
        mass = sum(p.w * p.h for p in pads) or 1.0
        lean = 1 if sum(p.x * p.w * p.h for p in pads) / mass >= 0 else -1
        r = random.Random(sd * 7.3)                            # its own dice: the same pot at every age
        half = max(6, round(Wb * r.uniform(0.21, 0.26)))
        cx = bx + round(lean * half * r.uniform(0.08, 0.22))
        cx = max(half + 2, min(W - half - 6, cx))
        self.pot = to_cells(make_pot(r, cx, half, Y0, 2 * deck_top, W))
