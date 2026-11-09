"""Palettes, colour helpers, half-block pixel helpers, cloud shapes and the landscape for sakura."""
import math, os, random

MODES = ["dawn", "day", "dusk", "night"]
TRUECOLOR = os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit")

PALETTES = {
    "dawn": dict(sky=[(70, 70, 140), (120, 110, 175), (185, 150, 195), (240, 175, 180), (255, 205, 170)],
                 sun=(255, 205, 160), glow=(255, 190, 170), sun_r=2.1, far=(175, 140, 175),
                 fuji=((155, 128, 192), (92, 78, 142)), snow=((255, 246, 250), (200, 186, 222)),
                 lake=((172, 148, 190), (78, 72, 138)), ripple=(240, 220, 238), mist=(250, 236, 242),
                 cloud=(255, 236, 236), light=(1.0, 0.94, 0.93), stars=False),
    "day": dict(sky=[(38, 88, 168), (68, 128, 204), (118, 174, 230), (172, 208, 240), (214, 232, 246)],
                sun=(255, 252, 228), glow=(252, 248, 225), sun_r=2.1, far=(150, 176, 206),
                fuji=((118, 132, 192), (66, 78, 142)), snow=((255, 255, 255), (198, 210, 236)),
                lake=((118, 166, 212), (36, 82, 148)), ripple=(220, 238, 252), mist=(246, 250, 255),
                cloud=(255, 255, 255), light=(1.0, 1.0, 1.0), stars=False),
    "dusk": dict(sky=[(30, 25, 72), (86, 46, 112), (160, 70, 126), (226, 112, 110), (250, 168, 102)],
                 sun=(238, 64, 52), glow=(246, 124, 92), sun_r=2.1, far=(150, 86, 122),
                 fuji=((116, 62, 108), (58, 34, 74)), snow=((255, 204, 214), (186, 138, 174)),
                 lake=((198, 110, 122), (58, 34, 80)), ripple=(255, 196, 176), mist=(242, 172, 178),
                 cloud=(250, 184, 164), light=(1.0, 0.84, 0.84), stars=False),
    "night": dict(sky=[(5, 8, 25), (12, 18, 50), (22, 32, 80), (36, 52, 108)],
                  sun=(246, 240, 214), glow=(46, 58, 110), sun_r=1.9, far=(34, 44, 80),
                  fuji=((58, 68, 110), (24, 29, 60)), snow=((216, 222, 242), (126, 136, 178)),
                  lake=((26, 36, 78), (5, 10, 30)), ripple=(84, 104, 164), mist=(72, 88, 134),
                  cloud=(62, 72, 112), light=(0.55, 0.6, 0.82), stars=True),
}
BLOSSOM = [(255, 248, 252), (255, 226, 238), (250, 202, 222), (240, 172, 202), (222, 142, 180),
           (196, 110, 152), (154, 74, 118)]
# the canopy, highlight -> deep shade; cherry bark, lit -> deep, plus pale lenticels
BLOOM_TONES = [(255, 246, 250), (255, 225, 237), (249, 199, 220), (240, 170, 200), (224, 138, 178),
               (194, 104, 150), (148, 70, 116)]
WOOD_TONES = [(150, 112, 98), (118, 84, 72), (90, 62, 55), (66, 44, 41), (44, 30, 29), (164, 140, 128)]
WARES = {"deck": (126, 86, 56), "seam": (86, 56, 34), "front": (70, 45, 30)}
PETAL_CHARS = "'`,."


def mix(a, b, t):
    t = 0.0 if t < 0 else 1.0 if t > 1 else t
    return (round(a[0] + (b[0] - a[0]) * t), round(a[1] + (b[1] - a[1]) * t), round(a[2] + (b[2] - a[2]) * t))


def ramp(stops, t):
    t = min(max(t, 0.0), 1.0) * (len(stops) - 1)
    i = min(int(t), len(stops) - 2)
    return mix(stops[i], stops[i + 1], t - i)


def tint(c, k):
    return (min(255, round(c[0] * k[0])), min(255, round(c[1] * k[1])), min(255, round(c[2] * k[2])))


_C256 = {}


def to256(c):
    """Nearest xterm-256 colour, for terminals without 24-bit support."""
    if c not in _C256:
        lv = [0, 95, 135, 175, 215, 255]
        idx = [min(range(6), key=lambda i: abs(lv[i] - v)) for v in c]
        cube_d = sum((v - lv[i]) ** 2 for v, i in zip(c, idx))
        g = max(0, min(23, round((sum(c) / 3 - 8) / 10)))
        gray_d = sum((v - (8 + 10 * g)) ** 2 for v in c)
        _C256[c] = 16 + 36 * idx[0] + 6 * idx[1] + idx[2] if cube_d <= gray_d else 232 + g
    return _C256[c]


def sgr(fg, bg):
    if TRUECOLOR:
        return f"\x1b[38;2;{fg[0]};{fg[1]};{fg[2]};48;2;{bg[0]};{bg[1]};{bg[2]}m"
    return f"\x1b[38;5;{to256(fg)};48;5;{to256(bg)}m"


def cell_px(c):
    """A cell's (top, bottom) pixel colours. Text glyphs count as their background."""
    ch, fg, bg = c
    return (bg, fg) if ch == "▄" else (fg, bg) if ch == "▀" else (bg, bg)


def px_cell(top, bot):
    """Two stacked pixels as one cell. Always ▄ (bottom colour on the top colour), never ▀: block
    glyphs in SF Mono (Terminal's default font) stop 15% short of the cell top, so ▀ leaves a
    stripe of the bottom colour across every cell, while ▄ covers its half almost exactly."""
    return (" ", top, top) if top == bot else ("▄", bot, top)


def paint(f, cells):
    """Composite [(x, y, top, bottom)] pixels onto frame f. None = see-through, a float = darken
    what's underneath by that much (shadows); anything else is a colour."""
    for x, y, a, b in cells:
        if a.__class__ is tuple and b.__class__ is tuple:
            f[y][x] = (" ", a, a) if a == b else ("▄", b, a)
        elif a is not None or b is not None:
            t, u = cell_px(f[y][x])
            t = t if a is None else mix(t, (0, 0, 0), a) if a.__class__ is float else a
            u = u if b is None else mix(u, (0, 0, 0), b) if b.__class__ is float else b
            f[y][x] = (" ", t, t) if t == u else ("▄", u, t)


_LC = (-0.35, -0.85, 0.45)
_LCN = math.sqrt(sum(v * v for v in _LC))


def make_cloud(rng, size, wisp=False):
    """A cloud as pixels {(dx, dy): (lit, alpha)}, lit in 0..1 (shade -> highlight), dy in pixel rows.
    Cumulus: a flat-bottomed heap of spheres lit from above. Wisp: a thin, fading streak."""
    px = {}
    if wisp:
        w, ph = max(8, round(size * rng.uniform(1.6, 3.0))), rng.uniform(0, 6.3)
        thick = rng.random() < 0.5
        for x in range(w):
            u = x / (w - 1) * 2 - 1
            body = 1 - u * u
            if body < 0.45 and rng.random() < 0.3:              # frayed ends
                continue
            y = 1 + round(0.7 * math.sin(x * 0.13 + ph))
            px[(x, y)] = (1.0, 0.3 + 0.5 * body)
            if thick and body > 0.5 + 0.3 * math.sin(x * 0.5 + ph):
                px[(x, y + 1)] = (0.67, 0.25 + 0.4 * body)
        return px
    # cumulus: a flat-bottomed base tier, a billowing middle, a towering top, and small bumps
    # along the upper edge for that cauliflower look; lit from above, shadowed in its creases
    w = max(8, round(size * rng.uniform(0.9, 1.3)))
    h = max(4, round(w * rng.uniform(0.42, 0.55)))
    base, nb = h - 1, max(2, w // 6)
    spheres = []
    for i in range(nb):
        r = h * rng.uniform(0.22, 0.3)
        spheres.append((r + (w - 2 * r) * i / (nb - 1) + rng.uniform(-1, 1), base - r * 0.5, r))
    for _ in range(max(1, nb - 1)):
        spheres.append((rng.uniform(w * 0.2, w * 0.8), base - h * rng.uniform(0.35, 0.5), h * rng.uniform(0.28, 0.36)))
    for _ in range(rng.randint(1, 2)):
        r = h * rng.uniform(0.25, 0.34)
        spheres.append((rng.uniform(w * 0.3, w * 0.7), max(r, base - h * rng.uniform(0.6, 0.72)), r))
    for _ in range(nb * 2):
        sx, sy, r = rng.choice(spheres)
        t = rng.uniform(math.pi * 1.1, math.pi * 1.9)
        spheres.append((sx + math.cos(t) * r * 0.85, sy + math.sin(t) * r * 0.85, r * rng.uniform(0.3, 0.45)))
    best = {}                                                       # each sphere paints only its own box
    for sx, sy, r in spheres:
        for y in range(max(0, int(sy - r)), min(h, int(sy + r) + 1)):
            for x in range(int(sx - r) - 1, int(sx + r) + 2):
                d2 = (x - sx) ** 2 + (y - sy) ** 2
                if d2 <= r * r:
                    hz = math.sqrt(r * r - d2)
                    if hz > best.get((x, y), (-1.0,))[0]:
                        best[(x, y)] = (hz, (x - sx) / r, (y - sy) / r, r)
    for (x, y), (hz, nx, ny, r) in best.items():
        nz = hz / r
        lit = 0.24 + 0.62 * max(0.0, (nx * _LC[0] + ny * _LC[1] + nz * _LC[2]) / _LCN) + 0.24 * nz
        lit -= 0.38 * (y / h) ** 2
        px[(x + 2, y)] = (round(max(0.0, min(1.0, lit)) * 4) / 4, 1.0)
    return px


def paint_landscape(base, P, W, H, hz, sun, fuji, water0, open_sky, ok):
    """The sun (or moon) with its glow, the far ridge and Fuji, painted into base with half-cell
    (▄) edges. open_sky / ok are cleared where stars / clouds mustn't show."""
    r, sx, sy = P["sun_r"], *sun
    R = r + 3.0
    for y in range(max(0, sy - 6), min(hz, sy + 7)):
        for x in range(max(0, sx - 12), min(W, sx + 13)):
            dx = (x - sx) / 2.0
            d = math.hypot(dx, y - sy)
            bg = base[y][x][2]
            if d < R:
                bg = mix(bg, P["glow"], (1 - max(0.0, d - r) / (R - r)) ** 2 * 0.75)
                open_sky[y][x] = False
            top, bot = math.hypot(dx, y - 0.25 - sy) <= r, math.hypot(dx, y + 0.25 - sy) <= r
            base[y][x] = px_cell(P["sun"] if top else bg, P["sun"] if bot else bg)
    if P["stars"]:                                                  # the moon's craters
        for cx, cy, ch in ((sx - 1, sy, "."), (sx + 1, sy - 1, "'")):
            if 0 <= cx < W and 0 <= cy < H and base[cy][cx][0] == " " and base[cy][cx][2] == P["sun"]:
                base[cy][cx] = (ch, mix(P["sun"], (0, 0, 0), 0.25), P["sun"])
    k = max(1.0, H / 24)                                            # distant hazy ridge, half-cell skyline
    for x in range(W):
        ridge = hz - k * (2.5 + 1.6 * math.sin(x * 0.17 / k + 0.5) + 0.9 * math.sin(x * 0.41 / k + 2.0))
        top = math.ceil(ridge * 2 - 0.5)                            # first ridge pixel, in half rows
        for y in range(max(0, top // 2), hz):
            c = mix(P["far"], water0, (y - ridge) / max(1.0, hz - ridge) * 0.35)
            base[y][x] = px_cell(base[y][x][2], c) if 2 * y < top else (" ", c, c)
            open_sky[y][x] = ok[y][x] = False
    paint_fuji(base, P, W, hz, *fuji, open_sky, ok)
    paint_treeline(base, P, W, hz, open_sky, ok)


def paint_fuji(base, P, W, hz, px, py, hb, fh, open_sky, ok):
    """Fuji in half-block pixels, after pixel-art paintings of it: broad flared slopes and a flat
    crater rim; snow lit white on the sun's side and blue in shadow, running down the ridges in
    long fingers with shadowed gullies between; blue rock below, fading into the haze."""
    soft, top = max(1.6, hb * 0.08), max(1.5, hb * 0.05)          # a broad, flat crater rim

    def hw(depth):
        return top + (hb - top) * (depth / fh) ** 1.6

    def pixel(x, Y):
        depth = (Y + 0.5) / 2 - py
        if depth < 0 or abs(x - px) > hw(depth):
            return None
        a = (x - px) / max(0.6, hw(depth))                          # -1..1 across: lines from the summit
        ridge = 0.5 * math.sin(a * 11 + 1.3) + 0.3 * math.sin(a * 27 + 0.4) + 0.2 * math.sin(a * 53 + 2.1)
        shade = 1 / (1 + math.exp(-(x - px) / soft))                # 0 = sunlit (left) .. 1 = shadow
        line = fh * (0.33 + 0.05 * math.sin(a * 4 + 0.7)) * (1 + 0.55 * max(0.0, ridge))
        if depth <= line:                                           # snow, its gullies in shadow
            k = shade * 0.8 + (0.34 if ridge < -0.3 else 0.0) + (0.2 if depth > line * 0.88 else 0.0)
            return mix(P["snow"][0], P["snow"][1], min(1.0, round(k * 3) / 3))
        k = shade * 0.8 + (0.3 if ridge < -0.25 else 0.0)
        c = mix(P["fuji"][0], P["fuji"][1], min(1.0, round(k * 3) / 3))
        return mix(c, P["far"], min(1.0, depth / fh) ** 2 * 0.4)

    for y in range(max(0, py), hz):
        reach = hw(y + 1 - py) + 1
        for x in range(max(0, int(px - reach)), min(W, int(px + reach) + 1)):
            t, b = pixel(x, 2 * y), pixel(x, 2 * y + 1)
            if t is None and b is None:
                continue
            under = cell_px(base[y][x])
            base[y][x] = px_cell(t or under[0], b or under[1])
            open_sky[y][x] = ok[y][x] = False


def paint_treeline(base, P, W, hz, open_sky, ok):
    """Dark pines along the far shore, in front of Fuji and the hills (the lake reflects them):
    clumps of narrow conifers, their sunward edges a shade lighter, softened by the haze."""
    rng, h = random.Random(11), [0.0] * (W + 8)                     # heights in half rows
    x = -4.0
    while x < W + 4:
        dense = 0.5 + 0.5 * math.sin(x * 0.07 + 1.1) * math.sin(x * 0.023 + 0.4)
        tall = rng.uniform(3.0, 6.0 + 8.0 * dense)
        half = tall * rng.uniform(0.16, 0.24) + 0.6
        for c in range(int(x - half) - 1, int(x + half) + 2):
            if 0 <= c + 4 < len(h):
                h[c + 4] = max(h[c + 4], tall * (1 - abs(c - x) / half), 1.2 + dense)
        x += rng.uniform(1.0, 2.2 + 3.0 * (1 - dense))
    dark, lit = (tint(mix(c, P["far"], 0.25), P["light"]) for c in ((30, 62, 52), (50, 92, 70)))
    for x in range(W):
        height = h[x + 4]
        col = lit if h[x + 3] < height - 0.4 else dark              # the slope facing the sun
        for y in range(max(0, hz - 1 - int(height // 2) - 1), hz):
            t = col if 2 * hz - 2 * y <= height else None           # pixel rows counted up from the shore
            b = col if 2 * hz - 2 * y - 1 <= height else None
            if t is None and b is None:
                continue
            under = cell_px(base[y][x])
            base[y][x] = px_cell(t or under[0], b or under[1])
            open_sky[y][x] = ok[y][x] = False
