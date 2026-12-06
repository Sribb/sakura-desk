"""The painted scene: sky, clouds, Fuji, lake, pot, tree and petals, one frame at a time."""
import bisect, math, os, random, time, unicodedata

from art import (BLOOM_TONES, BLOSSOM, PALETTES, PETAL_CHARS, WARES, WOOD_TONES, cell_px, make_cloud, mix,
                 paint, paint_landscape, px_cell, ramp, tint)
from bonsai import BUD, WOOD, Tree
from decor import Decor
from garden import SceneGarden                                      # the growing garden (garden.py)
import tracker

FX_RAMP = "@%#*+=-:. "                      # dense -> settled, for the box's fade in / out
BOX_BG, BOX_EDGE = (22, 22, 24), (244, 182, 204)
LACQUER, TIP, SILL, PLAQUE, GOLD = (200, 62, 46), (150, 40, 32), (172, 52, 40), (34, 24, 27), (232, 192, 116)
SEAL, PAPER = (120, 22, 28), (255, 238, 224)
try:
    import config  # noqa: E402  (your settings: ~/.config/sakura/settings.toml)
except Exception:                                                   # never let a bad settings module stop the desk
    config = None
if config:                                                          # the frame's colours come from your settings
    try:
        LACQUER = config.rgb(config.get("colors.frame"))
        TIP, SILL, SEAL = config.shade(LACQUER, 0.75), config.shade(LACQUER, 0.86), config.rgb(config.get("colors.seal"))
    except Exception:
        pass
KASAGI = (44, 30, 32)                       # the torii's black top beam, as on the lake torii (decor.py "D")


def desk_box(cols, rows):
    """Where desk mode's floating shell sits, as (x, y, w, h) including its border: the left
    side, leaving sky above it, the lake and deck below it, and the tree to its right."""
    if cols < 70 or rows < 18:
        return 1, 1, cols - 2, rows - 2
    return 1, 1, round(cols * (config.get("desk.box_width", 0.62) if config else 0.62)), rows - 3                       # big, anchored left; deck stays visible


TERMINAL_MODE = os.path.expanduser("~/.config/sakura/terminal-mode")   # present = terminal-only mode


def terminal_mode():
    return os.path.exists(TERMINAL_MODE)


def shell_size(cols, rows):
    """The shell popup's (cols, rows) in a window this size: between the posts, from under the beam
    down over the sill (desk.sh popup places it; keep the two in step). Terminal-only mode: the
    whole window."""
    if terminal_mode():
        return cols, rows
    _, _, w, h = desk_box(cols, rows)
    return w - 2, h - 1


def desk_frame(cols, rows):
    """The shell box's frame, painted by the scene around the borderless tmux popup, as a myojin
    torii: a black kasagi capping a red-lacquer beam, both overhanging two red posts, the kasagi's
    ends swept up; gold corner fittings (kanagu) where the posts meet the beam and the sill; a dark
    and a 桜 seal stamped on the sill. (No plaque text: the user knows the keys.)
    The popup covers the sill, and the shell's last bar row repaints it (inner.tmux.conf
    status-format[2]): keep the two in step. There the seal is the hide button.
    Whole cells for anything that stacks: block glyphs (▀ ▐) draw short in some terminals, which
    left the posts dashed. The kasagi is a single row of ▄, which covers its half almost exactly,
    so it sits flush on the beam. {(x, y): (ch, fg, bg)}, bg None = the scene shows through.
    桜 is two cells wide, so the cell after it holds "" (the renderer skips it)."""
    x0, y0, w, h = desk_box(cols, rows)
    x1, y1, cells = x0 + w - 1, y0 + h - 1, {}

    def put(x, y, ch, fg, bg):
        if 0 <= x < cols and 0 <= y < rows:
            cells[(x, y)] = (ch, fg, bg)

    for x in range(x0 - 1, x1 + 2):                                 # the kasagi, its tips raised a half row
        if x in (x0 - 1, x1 + 1):
            put(x, y0 - 1, " ", KASAGI, KASAGI)
        else:
            put(x, y0 - 1, "▄", KASAGI, None)
    for x in range(x0 - 1, x1 + 2):                                 # the beam, overhanging the posts
        put(x, y0, " ", LACQUER, TIP if x in (x0 - 1, x1 + 1) else LACQUER)
    for y in range(y0 + 1, y1 + 1):                                 # the posts and the sill
        put(x0, y, " ", LACQUER, LACQUER)
        put(x1, y, " ", LACQUER, LACQUER)
    for x in range(x0 + 1, x1):
        put(x, y1, " ", SILL, SILL)
    if w > 6:                                                       # gold kanagu on the four corners
        for x, y, ch, bg in ((x0, y0, "┏", LACQUER), (x0 + 1, y0, "━", LACQUER),
                             (x1 - 1, y0, "━", LACQUER), (x1, y0, "┓", LACQUER),
                             (x0, y1, "┗", LACQUER), (x0 + 1, y1, "━", SILL),
                             (x1 - 1, y1, "━", SILL), (x1, y1, "┛", LACQUER)):
            put(x, y, ch, GOLD, bg)
    if w > 16:
        for i, ch in enumerate((" ", "桜", "", " ")):
            put(x1 - 7 + i, y1, ch, PAPER, SEAL)
    return cells


def wide(ch):
    return unicodedata.east_asian_width(ch) in ("W", "F")


class Cloud:
    __slots__ = ("x", "ix", "top", "rows", "w", "h", "lane", "speed", "alpha", "depth", "shape", "cells", "front")


class Scene(SceneGarden):
    def __init__(self, cols, rows, mode, desk=False):
        self.mode, self.rng, self.desk = mode, random.Random(), desk
        self.petals, self.wind, self.spawn_acc = [], 0.6, 0.0
        self.greeting, self.show_hint, self.fx = ("", ""), False, None   # no key guide (removed): he knows them
        self.box_open, self.fx_at = False, -1e9                    # desk mode: is the shell box up?
        self.have, self.log_seen, self.log_checked, self.want_log = set(), None, -1e9, False
        self.plant_garden()
        self.resize(cols, rows, animate=True)

    def resize(self, cols, rows, animate=False):
        """Lay the whole scene out to fill the window: deck, pot, lake, Fuji, tree. On a resize
        (e.g. zooming the font) the same tree, clouds and petals carry over, just re-fitted."""
        ow, oh = getattr(self, "W", cols), getattr(self, "H", rows)
        W, H = self.W, self.H = cols, rows
        self.deck_top = H - (2 if H < 30 else 3)
        self.pot_h = 2 if H < 34 else 3
        self.soil = self.deck_top - self.pot_h - 1
        self.hz = self.soil - max(2, round(H * 0.08))                 # horizon
        # the bonsai gets ~60% of the width but stays wider than tall, like a real bonsai
        self.TW = round(min(W * (0.68 if W < 130 else 0.60), (self.soil - 1) * 2.8))
        self.TH = round(min(self.soil - 2, self.TW / 2.1))
        self.bx = W - self.TW // 2 - 2
        self.greet_x = 2
        # Fuji: broad and low, tucked behind the tree on the left
        self.hb, self.px = W * 0.30, round(W * 0.24)
        self.fh = max(3, min(self.hz - 2, round(self.hb * 0.55)))
        if self.desk:                                               # keep the tree clear of the shell box
            box_x, _, box_w, _ = desk_box(cols, rows)
            free = W - (box_x + box_w) - 3
            self.greet_x = box_x + box_w + 2 if free >= 24 else -1  # greeting moves right of the box
            if free >= 20:
                self.TW = round(min(free, (self.soil - 1) * 2.8))
                self.TH = round(min(self.soil - 2, self.TW / 2.5))  # a little lower, so Fuji's peak clears it
                self.bx = W - self.TW // 2 - 2
                # Fuji moves out from behind the box: it rises behind the bonsai, the peak above the crown
                sl = box_x + box_w + 1
                self.hb, self.px = (W - sl) * 0.9, round(sl + (W - sl) * 0.5)
                self.fh = max(3, min(self.hz - 6, round(self.hb * 0.5)))
        self.grow_to_garden(fresh=True)                             # a younger tree is smaller
        self.py = self.hz - self.fh
        self.sx = max(5, round(self.px - self.hb * 0.55))
        self.sy = min(max(6, round(self.py * 0.6)), self.hz - 4)
        if self.desk and self.greet_x >= 0:                         # the sun in view too, above the greeting's line
            self.sx, self.sy = round(self.greet_x + (W - self.greet_x) * 0.2), max(6, min(self.py, 9))
        self.box = desk_box(cols, rows) if self.desk else None
        self.frame_cells = desk_frame(cols, rows) if self.desk else {}
        for p in self.petals:
            p[0], p[1] = p[0] * W / ow, min(p[1] * H / oh, self.deck_top)
        self.tree = None
        self.fx_noise = [[self.rng.random() for _ in range(W)] for _ in range(H)]
        self.cloud_seed = getattr(self, "cloud_seed", self.rng.random())   # same clouds after a resize
        self.clouds = self.make_clouds()
        self.build_base()
        self.new_tree(animate, getattr(self, "tree_seed", None) or self.garden_seed(), replant=False)

    def new_tree(self, animate=True, seed=None, replant=True):
        """A new tree, or (given its seed) the same tree re-fitted to a new window size. A new one is
        replanted in the garden, so every window shows it from now on (its growth carries over)."""
        self.tree_seed = self.rng.random() if seed is None else seed
        if seed is None and replant:
            self.replant_garden(self.tree_seed)
        tw, th, age = self.tree_box()                               # full-size design, drawn at its age
        self.tree = Tree(self.W, self.soil, self.bx, tw, th, self.deck_top, random.Random(self.tree_seed), age)
        self.place_decor()
        self.grow_start = time.monotonic() if animate else -1e9
        self.thin_tree()
        self.color_tree()

    def place_decor(self):
        """The fisherman and the log's unlocks, laid out on the lake that's in view."""
        if self.tree is not None:
            xs = [c[0] for c in self.tree.pot] or [self.bx]
            x_lo = self.box[0] + self.box[2] + 1 if self.desk and self.greet_x >= 0 else 0
            self.decor = Decor(self.W, self.H, self.hz, self.deck_top, self.soil, x_lo, self.bx, min(xs), max(xs),
                               self.mode)

    def refresh_log(self, now):
        """What the fisherman's log has unlocked; re-read whenever the log changes."""
        if now - self.log_checked < 1.0:
            return
        self.log_checked = now
        try:
            seen = os.stat(tracker.PATH).st_mtime_ns
        except OSError:
            seen = 0
        if seen != self.log_seen:
            self.log_seen = seen
            try:
                self.have = (tracker.stats(tracker.load())["unlocked"]   # unlocks: the fisherman add-on
                             if not config or config.addon("fisherman") else set())
            except Exception:                                       # a bad log must never take the scene down
                self.have = set()

    def fisherman_at(self, x, y, now):
        x0, y0, x1, y1 = self.decor.boat_box(now)
        return x0 <= x <= x1 and y0 <= y <= y1

    def color_tree(self):
        """Turn the tree's and pot's pixels into colours for the current time of day."""
        if self.tree is None:
            return
        wood, bloom, L = self.wood, self.bloom, PALETTES[self.mode]["light"]

        def col(p):
            return None if p is None else (wood if p[1] == WOOD else bloom)[p[2]]

        def pot(v):
            return v if v is None or v.__class__ is float else tint(v, L)

        self.tree_full = [(x, y, col(a), col(b)) for x, y, a, b in self.tree_cells]   # less any thinned
        self.pot_cells = [(x, y, pot(a), pot(b)) for x, y, a, b in self.tree.pot if y < self.H]

    def growing(self, el):
        """The tree part-way through growing: wood first, then buds that open into blossom."""
        wood, bloom, bud = self.wood, self.bloom, self.bloom[5]

        def col(p):
            if p is None or p[0] > el:
                return None
            return wood[p[2]] if p[1] == WOOD else bud if el - p[0] < BUD else bloom[p[2]]

        return [(x, y, col(a), col(b)) for x, y, a, b in self.tree_cells]

    # ---- clouds: pixel sprites baked into a sky layer, repainted only where one moves. They fly in
    # horizontal lanes: a lane drifts at one speed (higher = nearer = faster) and its clouds keep their
    # spacing and share a flat base, like real cumulus, so no two clouds ever overlap.
    def make_clouds(self):
        r, scale = random.Random(self.cloud_seed), max(1.0, self.W / 90) ** 0.6
        top, floor, y, clouds, self.lanes = 8, 2 * self.hz - 8, 8, [], []   # pixel rows
        while True:
            depth = max(0.0, 1 - (y - top) / max(1, floor - top))
            size = (5 + 10 * depth) * scale
            h = math.ceil(size * 0.72) + 1                          # the tallest cloud this size makes
            if y + h > floor:
                break
            self.lanes.append((y + h - 1, depth, size, size * r.uniform(2.5, 5.0), 0.12 + 0.4 * depth))
            x = r.uniform(-size, self.lanes[-1][3])
            while x < self.W:
                clouds.append(self.new_cloud(r, len(self.lanes) - 1, x))
                x += clouds[-1].w + self.lanes[-1][3] * r.uniform(0.6, 1.4)
            y += h + r.randint(1, 4)
        return clouds

    def new_cloud(self, r, lane, x):
        base, depth, size, _, speed = self.lanes[lane]
        c, wisp = Cloud(), r.random() < 0.25
        c.shape, c.lane, c.depth, c.speed = make_cloud(r, size, wisp), lane, depth, speed
        c.front = not wisp and depth > 0.7                         # near clouds may pass in front of Fuji
        c.w, c.h = max(dx for dx, _ in c.shape) + 1, max(dy for _, dy in c.shape) + 1
        c.alpha = 0.45 + 0.3 * depth if wisp else 0.82 + 0.18 * depth
        c.top = base - c.h + 1 - (round(size * 0.3) if wisp else 0)
        c.rows = (max(0, c.top // 2), min(self.H - 1, (c.top + c.h - 1) // 2))
        c.x, c.ix, c.cells = float(x), math.floor(x), []
        return c

    def color_cloud(self, c):
        P = PALETTES[self.mode]
        lit = P["cloud"]
        haze = ramp(P["sky"], c.top / max(1, 2 * self.hz - 1))    # far clouds melt into the sky behind
        shadow = mix(P["sky"][1], (150, 140, 200), 0.3)            # lavender-blue undersides
        stops = [mix(s, haze, 0.22 * (1 - c.depth)) for s in
                 (mix(lit, shadow, 0.62), mix(lit, shadow, 0.42), mix(lit, P["sky"][2], 0.2), lit,
                  mix(lit, (255, 255, 255), 0.5))]
        cells = {}
        for (dx, dy), (v, a) in c.shape.items():
            Y = c.top + dy
            cells.setdefault((dx, Y >> 1), [None, None])[Y & 1] = (ramp(stops, v), a * c.alpha)
        c.cells = [(dx, y, a, b) for (dx, y), (a, b) in cells.items()]

    def stamp(self, c, x0, x1, y0, y1):
        sky, ok, ix = self.sky, self.front_ok if c.front else self.cloud_ok, c.ix
        for dx, y, a, b in c.cells:
            x = ix + dx
            if x0 <= x <= x1 and y0 <= y <= y1 and ok[y][x]:
                t, u = cell_px(sky[y][x])
                sky[y][x] = px_cell(t if a is None else mix(t, a[0], a[1]), u if b is None else mix(u, b[0], b[1]))

    def repaint(self, x0, x1, y0, y1):
        x0, x1 = max(0, x0), min(self.W - 1, x1)
        if x0 > x1:
            return
        for y in range(y0, y1 + 1):
            self.sky[y][x0:x1 + 1] = self.base[y][x0:x1 + 1]
        for c in self.clouds:                                       # far to near
            if c.ix <= x1 and c.ix + c.w > x0 and c.rows[0] <= y1 and c.rows[1] >= y0:
                self.stamp(c, x0, x1, y0, y1)

    def build_sky(self):
        self.sky = [row[:] for row in self.base]
        self.clouds.sort(key=lambda c: c.depth)
        for c in self.clouds:
            self.color_cloud(c)
            self.stamp(c, 0, self.W - 1, 0, self.H - 1)

    def drift_clouds(self, dt):
        for i, c in enumerate(self.clouds):
            c.x += c.speed * dt
            nx = math.floor(c.x)
            if nx == c.ix:
                continue
            if nx >= self.W:                                        # off the right: another joins its lane,
                lane = [o.ix for o in self.clouds if o.lane == c.lane and o is not c]   # behind the last one
                n = self.new_cloud(self.rng, c.lane, 0)
                gap = self.lanes[c.lane][3] * self.rng.uniform(0.6, 1.4)
                n.x = min(min(lane, default=0), 0) - gap - n.w
                n.x = n.x + c.x - nx                                # keep the lane's sub-column phase
                n.ix = math.floor(n.x)
                self.clouds[i] = n
                self.color_cloud(n)
                self.repaint(c.ix, c.ix + c.w, *c.rows)
            else:
                old, c.ix = c.ix, nx
                self.repaint(min(old, nx), max(old, nx) + c.w, *c.rows)

    def build_base(self):
        """Everything that doesn't move: sky, sun, far hills, Fuji, lake and deck."""
        P = PALETTES[self.mode]
        W, H, hz, rng, L = self.W, self.H, self.hz, random.Random(7), P["light"]
        self.wood = [tint(c, L) for c in WOOD_TONES]
        self.bloom = [tint(c, L) for c in BLOOM_TONES]
        self.ware = {k: tint(v, L) for k, v in WARES.items()}
        self.blossom = [tint(ramp(BLOSSOM, i / 31), L) for i in range(32)]
        nl = self.deck_top - hz
        self.water = [mix(P["lake"][0], P["lake"][1], k / max(1, nl - 1)) for k in range(nl)]
        self.refl = {}
        base, open_sky = [], [[True] * W for _ in range(hz)]
        self.cloud_ok = ok = [[y < hz] * W for y in range(H)]       # where clouds may show: open sky
        self.front_ok = [[y < hz - 6] * W for y in range(H)]        # near clouds: in front of the mountains too
        for y in range(H):
            c = (ramp(P["sky"], y / max(1, hz - 1)) if y < hz else self.water[y - hz] if y < self.deck_top
                 else self.ware["deck"] if y < H - 1 else self.ware["front"])
            base.append([(" ", c, c)] * W)
        for y in range(self.deck_top, H - 1):                       # staggered plank seams
            for x in range(5 + 6 * (y - self.deck_top), W, 11):
                base[y][x] = ("|", self.ware["seam"], self.ware["deck"])
        paint_landscape(base, P, W, H, hz, (self.sx, self.sy), (self.px, self.py, self.hb, self.fh),
                        self.water[0], open_sky, ok)
        self.base = base
        cells = [(x, y) for y in range(hz - 2) for x in range(W)
                 if open_sky[y][x] and not (y <= 3 and self.greet_x - 1 <= x < self.greet_x + 33)]  # not on the greeting
        self.stars = [(x, y, rng.uniform(0, 6.3), rng.uniform(0.6, 2.2))
                      for x, y in rng.sample(cells, min(len(cells), int(len(cells) * 0.05)))]
        self.build_sky()
        self.color_tree()
        self.place_decor()

    # ---- interaction -------------------------------------------------
    def revealed(self, now):
        return bisect.bisect_right(self.tree.btimes, now - self.grow_start)

    def spawn(self, now, x=None, y=None, vx=0.0, vy=1.0):
        if x is None:
            n = self.revealed(now)
            if n:
                b = self.tree.blooms[self.rng.randrange(n)]
                x, y = b[1], b[2]
            else:
                x, y = self.rng.uniform(self.bx - self.TW / 2, self.W), 0.0
        self.petals.append([float(x), float(y), vx, vy, self.rng.uniform(0, 6.3), self.rng.randrange(12), 0.0])

    def gust(self, now, strength=7.0, count=None):
        self.wind = max(-9.0, min(9.0, self.wind + strength)) if abs(strength) < 7 else strength
        for _ in range(count if count is not None else round(30 * max(1.0, self.TW / 45))):
            self.spawn(now, vx=self.wind * 0.5)

    def burst(self, now, x, y):
        if 0 <= x < self.W and 0 <= y < self.H:
            for _ in range(14):
                self.spawn(now, x, y, self.rng.uniform(-5, 5), self.rng.uniform(-3, 0.5))

    # ---- one frame -----------------------------------------------------
    def frame(self, now, dt):
        P, W, H, hz, rng = PALETTES[self.mode], self.W, self.H, self.hz, self.rng
        self.drift_clouds(dt)
        f, base = [row[:] for row in self.sky], self.base

        def put(x, y, ch, fg, bg=None):
            if 0 <= x < W and 0 <= y < H:
                if bg is None:                                      # on a half-block cell, blend its two pixels
                    c = f[y][x]
                    bg = mix(c[1], c[2], 0.5) if c[0] == "▄" or c[0] == "▀" else c[2]
                f[y][x] = (ch, fg, bg)

        if P["stars"]:
            for x, y, ph, rate in self.stars:
                v = math.sin(now * rate + ph)
                if v > -0.4 and f[y][x] is base[y][x]:              # no stars through the clouds
                    put(x, y, "*" if v > 0.85 else "+" if v > 0.3 else ".",
                        mix(f[y][x][2], (255, 250, 232), 0.35 + 0.65 * (v + 0.4) / 1.4))
        for y in (hz - 2, hz - 1):
            for x in range(W):
                if math.sin((x + now * 0.8) * 0.35 + y * 2.1) + math.sin((x - now * 0.5) * 0.13 + y) > 1.05:
                    put(x, y, "~", mix(f[y][x][2], P["mist"], 0.55))
        # lake: wobbling reflection of the scene above, ripples, a glittering sun path
        nl = self.deck_top - hz
        for k in range(nl):
            off = round(0.9 * math.sin(now * 1.6 + k * 1.9)) if k else 0
            key = (k, off)
            if key not in self.refl:
                src, water, a = self.base[max(0, hz - 1 - k)], self.water[k], max(0.1, 0.42 - 0.3 * k / nl)
                self.refl[key] = [mix(water, src[min(W - 1, max(0, x + off))][2], a) for x in range(W)]
            row, cols = f[hz + k], self.refl[key]
            a1, a2, a3 = now * 2.2 + k * 2.7, -now * 1.1 + k, now * 7 + k * 5.3
            for x in range(W):
                c = cols[x]
                if abs(x - self.sx) <= 1 + k // 2 and math.sin(a3 + x * 3.1) > 0.1:
                    row[x] = ("=" if k < 2 else "-", mix(c, P["sun"], 0.85), c)
                elif math.sin(x * 0.9 + a1) + math.sin(x * 0.31 + a2) > 1.6:
                    row[x] = ("~", mix(c, P["ripple"], 0.6), c)
                else:
                    row[x] = (" ", c, c)
        self.refresh_log(now)
        self.refresh_garden(now)
        self.decor.draw_lake(f, now, self.have)                     # the fisherman, koi, pads, lake torii
        paint(f, self.pot_cells)
        el = now - self.grow_start                                  # the tree, revealed as it grows
        paint(f, self.tree_full if el >= self.tree.t_end else self.growing(el))
        self.decor.draw_front(f, now, self.have, self.mode in ("dusk", "night"))
        self.update_petals(now, dt, self.revealed(now), put)
        if H >= 20 and self.greet_x >= 0:                           # greeting, painted into the sky
            for row, text, col in ((1, self.greeting[0], (255, 236, 244)), (2, self.greeting[1], (226, 214, 232))):
                for i, ch in enumerate(text[: max(0, W - self.greet_x - 2)]):
                    put(self.greet_x + i, row, ch, col)
        if self.fx:
            try:
                self.draw_fx(f, now)
            except Exception:                                       # an effect must never take the scene down
                self.fx = None
        elif self.box_open:
            self.draw_box(f)
        return f

    def start_fx(self, kind, now):
        if not self.desk:
            return
        if kind == "burst":                                         # a Claude tab finished: petals fly
            self.gust(now, 3.0, round(45 * max(1.0, self.TW / 45)))
        elif kind in ("open", "close"):
            self.fx, self.fx_at, self.box_open = (kind, now), now, kind == "open"

    def draw_box(self, f):
        """The box while it's up: its frame, and a dark interior (hidden under the popup anyway,
        but keeping it still means nothing moving under there gets redrawn)."""
        x0, y0, w, h = self.box
        fill = [(" ", BOX_BG, BOX_BG)] * (w - 2)
        for y in range(y0 + 1, y0 + h - 1):
            f[y][x0 + 1:x0 + w - 1] = fill
        for (x, y), (ch, fg, bg) in self.frame_cells.items():
            f[y][x] = (ch, fg, f[y][x][2] if bg is None else bg)

    def draw_fx(self, f, now):
        """Desk mode: the shell box dissolves in out of ASCII dust (open) or crumbles away (close).
        The real tmux box appears on top as the fade-in completes / disappears as the fade-out starts."""
        kind, t0 = self.fx
        el = now - t0
        if kind == "open":
            if el > 1.3:                                            # box is up by now (or never came)
                self.fx = None
                return
            a = min(1.0, el / 0.18)                                   # quick: the box follows at 0.18 s
        else:
            a = 1.0 if el < 0.15 else 1.0 - (el - 0.15) / 0.40      # hold while the real box closes
            if a <= 0:
                self.fx = None
                return
        x0, y0, w, h = self.box
        x1, y1, last, fr = min(self.W, x0 + w) - 1, min(self.H, y0 + h) - 1, len(FX_RAMP) - 1, self.frame_cells
        for y in range(y0, y1 + 1):
            row, noise = f[y], self.fx_noise[y]
            for x in range(x0, x1 + 1):
                cell = fr.get((x, y))
                # the frame settles first; both halves of a wide glyph share one fate
                r = noise[x - 1 if cell and cell[0] == "" else x] * (0.5 if cell else 1.0)
                if r > a:
                    if r - a < 0.05:                                # sparkle along the moving front
                        row[x] = (".", mix(row[x][2], BOX_EDGE, 0.6), row[x][2])
                    continue
                d = min(1.0, (a - r) * 4)                           # 0 = just arrived, 1 = settled
                if d >= 1.0:
                    row[x] = ((cell[0], cell[1], row[x][2] if cell[2] is None else cell[2]) if cell
                              else (" ", BOX_BG, BOX_BG))
                else:
                    row[x] = (FX_RAMP[int(d * last)], mix(BOX_EDGE, BOX_BG, d * 0.8), mix(row[x][2], BOX_BG, d))
        if a > 0.6:                                                 # the parts outside the box: kasagi, beam ends
            for (x, y), (ch, fg, bg) in fr.items():
                if not (x0 <= x <= x1 and y0 <= y <= y1):
                    f[y][x] = (ch, fg, f[y][x][2] if bg is None else bg)

    def update_petals(self, now, dt, nb, put):
        """Petals drift and sway on the wind, land on the deck, then fade."""
        scale, bl, rng = max(1.0, self.TW / 45), self.blossom, self.rng
        if nb:
            self.spawn_acc += dt * 1.4 * scale
            while self.spawn_acc >= 1:
                self.spawn_acc -= 1
                self.spawn(now)
        self.wind += (0.6 - self.wind) * min(1.0, dt * 0.8)
        keep, ground = [], self.deck_top
        for p in self.petals:
            if p[6] > 0:
                p[6] -= dt
                if p[6] > 0:
                    keep.append(p)
                    put(int(p[0]), ground, ",", bl[p[5]])
                continue
            p[2] += (self.wind + 1.2 * math.sin(now * 1.7 + p[4]) - p[2]) * min(1.0, dt * 1.5)
            p[3] += (1.7 + 0.7 * math.sin(now * 2.3 + p[4]) - p[3]) * min(1.0, dt * 1.5)
            p[0] += p[2] * dt
            p[1] += p[3] * dt
            if p[1] >= ground:
                p[1], p[6] = ground, rng.uniform(2, 5)
                keep.append(p)
            elif -2 <= p[0] < self.W + 2 and p[1] >= -2:
                keep.append(p)
                if p[1] >= 0:
                    put(int(p[0]), int(p[1]), PETAL_CHARS[int(now * 5 + p[4] * 3) % 4], bl[p[5]])
        self.petals = keep[-round(260 * scale):]
