"""What lives on the lake and the deck: the fisherman in his boat (click him to open his log, see
tracker.py), and what the log unlocks: lily pads, a stone lantern, koi, a torii standing in the
lake, fireflies, a golden koi. Everything is half-block pixel art, composited pixel by pixel."""
import math, random

from art import PALETTES, cell_px, mix, px_cell, tint

BOAT = [                       # a wasen with its fisherman, facing right; rod, line and oar drawn apart
    "..........Aa.................",
    ".........AAaa................",
    "........AAAaaq...............",
    "......qAAAAaaaqq.............",
    ".......qqqqqqqqq.............",
    ".........iffF................",
    "........ijJJjFF..............",
    "........ijJJJjj..............",
    "..uuU...ijjjjjppp........eB..",
    "eeuuUeeepppppppppeeeeeeeeeBd.",
    "dBBBBBBBBBBBBBBBBBBBBBBBBBBd.",
    ".dbbbbbbbbbbbbbbbbbbbbbbbbd..",
    "..ddddddddddddddddddddddd....",
    "....KKKKKKKKKKKKKKKKKKK......",
]
LANTERN = [                    # a stone toro: jewel, roof, light box, platform, pillar, base
    "...hh...",
    "..HHHH..",
    "HHHHHHHH",
    ".hHHHHh.",
    "..sLLs..",
    "..sLLs..",
    ".SSSSSS.",
    "...Ss...",
    "...Ss...",
    "...Ss...",
    "..SSss..",
    ".SSSSss.",
]
TORII = [
    "DDDDDDDDDDDDD",
    ".RRRRRRRRRRR.",
    "..R.......R..",
    ".RRRRRRRRRRR.",
    "..R.......R..",
    "..R.......R..",
    "..R.......R..",
    "..R.......R..",
]
COLORS = {"A": (236, 210, 150), "a": (204, 172, 108), "q": (128, 100, 58), "F": (226, 178, 138),
          "f": (178, 130, 98), "i": (30, 40, 74), "j": (50, 66, 116), "J": (76, 98, 156), "p": (60, 62, 78),
          "u": (148, 120, 80), "U": (112, 88, 58), "e": (196, 148, 96), "B": (160, 108, 66), "b": (126, 82, 50),
          "d": (90, 58, 36), "K": (60, 38, 24),
          "H": (150, 150, 146), "h": (112, 112, 110), "S": (136, 136, 132), "s": (104, 104, 102),
          "R": (206, 64, 46), "D": (44, 30, 32)}
OAR = (120, 90, 56)
ROD, LINE, BOBBER = (178, 150, 96), (230, 230, 236), (232, 72, 60)     # a bamboo rod
GLOW, WINDOW_DAY = (255, 206, 120), (70, 62, 56)
KOI = ((242, 118, 48), (246, 240, 230))
GOLD_KOI = ((246, 196, 70), (255, 236, 160))
PAD, PAD_DARK, LOTUS = (86, 146, 78), (60, 112, 60), (246, 170, 200)


def sprite(rows, X0, Y0, colors, flip=False):
    """Pixels of a sprite whose top-left pixel lands at (X0, Y0)."""
    out = {}
    w = len(rows[0])
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row):
            if ch != ".":
                out[(X0 + (w - 1 - dx if flip else dx), Y0 + dy)] = colors[ch]
    return out


def blit(f, px, W, H):
    """Composite pixels {(X, Y): colour | (colour, alpha)} onto frame f (2 pixels per cell)."""
    cells = {}
    for (X, Y), c in px.items():
        if 0 <= X < W and 0 <= Y < 2 * H:
            cells.setdefault((X, Y >> 1), [None, None])[Y & 1] = c
    for (x, y), (a, b) in cells.items():
        t, u = cell_px(f[y][x])
        if a is not None:
            t = mix(t, a[0], a[1]) if len(a) == 2 else a
        if b is not None:
            u = mix(u, b[0], b[1]) if len(b) == 2 else b
        f[y][x] = px_cell(t, u)


class Decor:
    def __init__(self, W, H, hz, deck_top, soil, x_lo, bx, pot_l, pot_r, mode):
        """Lay things out on the visible lake: x_lo is where the lake comes into view (right of the
        shell box in desk mode), bx the trunk's column, pot_l..pot_r the pot's columns."""
        self.W, self.H, self.hz, self.deck_top = W, H, hz, deck_top
        L = PALETTES[mode]["light"]
        self.night = mode in ("dusk", "night")
        self.col = {k: tint(v, L) for k, v in COLORS.items()}
        self.rod, self.line, self.bobber = tint(ROD, L), tint(LINE, L), tint(BOBBER, L)
        self.pad, self.pad_dark, self.lotus = tint(PAD, L), tint(PAD_DARK, L), tint(LOTUS, L)
        lake_bottom = 2 * deck_top - 1
        # the boat sits out on open water above the pot, clear of the trunk, its rod reaching away
        self.wl = min(2 * hz + 6, 2 * soil - 3)                     # its waterline, in pixel rows
        bw, reach = len(BOAT[0]), len(BOAT[0]) + 6
        wide_l, wide_r = (x_lo + 2, bx - 9), (bx + 9, W - 2)
        self.face = 1 if wide_r[1] - wide_r[0] >= reach or wide_r[1] - wide_r[0] >= wide_l[1] - wide_l[0] else -1
        room = wide_r if self.face > 0 else wide_l
        spare = max(0, room[1] - room[0] - reach)
        self.boat_x = room[0] + spare // 2 if self.face > 0 else room[1] - bw - spare // 2
        self.drift = min(3, spare // 2)
        left, right = (x_lo + 2, pot_l - 3), (pot_r + 3, W - 3)
        side = right if self.face > 0 else left
        other = right if side is left else left                    # the lantern stands at its far end,
        self.lantern_x = other[1] - 8 if other is right else other[0] + 1   # the pads float in between
        self.lantern_ok = other[1] - other[0] >= 10
        span = (other[0], other[1] - 11) if other is right else (other[0] + 10, other[1])
        span = span if span[1] - span[0] >= 6 else side
        self.pads = []
        rng = random.Random(5)
        for i in range(4):
            self.pads.append((rng.randint(span[0], max(span[0], span[1] - 4)),
                              rng.randint(max(2 * hz + 3, lake_bottom - 7), lake_bottom - 2)))
        self.torii_x = x_lo + 4 if self.face > 0 else W - 16          # on the far shore, away from the boat
        self.koi_box = (x_lo + 2, W - 3, max(2 * hz + 4, lake_bottom - 8), lake_bottom - 1)
        self.flies = [(rng.uniform(x_lo, W), rng.uniform(2 * hz - 22, 2 * hz + 4), rng.uniform(0, 6.3),
                       rng.uniform(0.6, 1.6)) for _ in range(16)]

    def place(self, dx, x0):
        """Sprite column dx -> screen column, for the way the boat is facing."""
        return x0 + dx if self.face > 0 else x0 + len(BOAT[0]) - 1 - dx

    def boat_box(self, now):
        """The fisherman, his boat and rod, (x0, y0, x1, y1) in cells, for clicks."""
        x = self.boat_x + round(self.drift * math.sin(now * 0.05))
        xs = (self.place(-4, x), self.place(33, x))
        return min(xs) - 1, max(0, (self.wl - 16) // 2), max(xs) + 1, min(self.H - 1, (self.wl + 3) // 2)

    def draw_lake(self, f, now, have):
        """On the water, behind the pot and tree: pads, koi, the lake torii, the boat."""
        W, H, px = self.W, self.H, {}
        if "torii" in have:
            base = 2 * self.hz + 2
            t = sprite(TORII, self.torii_x, base - len(TORII), self.col)
            px.update(t)
            for (X, Y), c in t.items():                             # its reflection, rippling
                ry = 2 * base - Y + 1
                px[(X + round(0.6 * math.sin(now * 1.7 + ry)), ry)] = (c, 0.35)
        if "lily" in have:
            for i, (x, y) in enumerate(self.pads):
                bob = round(0.5 + 0.5 * math.sin(now * 0.8 + i))
                for dx in range(5):
                    for dy in range(2):
                        if not (dy == 0 and dx in (0, 4)) and not (dx == 2 and dy == 0):
                            px[(x + dx, y + dy + bob)] = self.pad if dy == 0 or dx in (1, 2) else self.pad_dark
                if i == 1:
                    px[(x + 2, y - 1 + bob)] = self.lotus
                    px[(x + 1, y + bob)] = self.lotus
        for kind, colors, phase in (("koi", KOI, 0.0), ("koi", KOI, 2.6), ("golden koi", GOLD_KOI, 4.4)):
            if kind in have:
                self.koi(px, now, colors, phase)
        x = self.boat_x + round(self.drift * math.sin(now * 0.05))
        bob = round(0.5 + 0.5 * math.sin(now * 1.3))
        wl, top = self.wl, self.wl - 12 + bob                        # sprite row 12 sits at the waterline
        bite = (now % 23) < 1.2                                     # now and then, a nibble
        boat = sprite(BOAT, x, top, self.col, flip=self.face < 0)
        for (X, Y), c in list(boat.items()):
            if Y >= wl:                                             # the keel, seen through the water
                boat[(X, Y)] = (c, 0.6 if Y == wl else 0.35)
            elif Y >= top + 9:                                      # and the hull's dark reflection
                px[(X + round(0.6 * math.sin(now * 2 + Y)), 2 * wl - Y + 1)] = (self.col["d"], 0.28)
        px.update(boat)
        for i in range(6):                                          # the sculling oar off the stern
            Y = top + 8 + i
            px[(self.place(2 - i, x), Y)] = (OAR, 0.5) if Y >= wl else OAR
        tip = 18 + (1 if bite else 0)                               # a bamboo rod, bending under the line
        for i in range(19):
            u = i / 18
            px[(self.place(14 + i, x), top + 6 - round(9 * u - 2.5 * u * u) + (1 if bite and i > 14 else 0))] = self.rod
        lx = self.place(32, x)
        for Y in range(top - 1 + (1 if bite else 0), wl + (1 if bite else 0)):
            px[(lx, Y)] = (self.line, 0.45)
        px[(lx, wl + (1 if bite else 0))] = self.bobber
        blit(f, px, W, H)
        if bite:                                                    # rings spreading from the bobber
            y = min(H - 1, wl // 2 + 1)
            for dx in (-2, 2):
                if 0 <= lx + dx < W:
                    c = f[y][lx + dx]
                    f[y][lx + dx] = ("~", mix(c[2], (255, 255, 255), 0.5), c[2])

    def koi(self, px, now, colors, phase):
        x0, x1, y0, y1 = self.koi_box
        if x1 - x0 < 8:
            return
        t = now * 0.07 + phase
        cx, rx = (x0 + x1) / 2, (x1 - x0) / 2 - 3
        X = cx + rx * math.sin(t)
        Y = round((y0 + y1) / 2 + (y1 - y0) / 2 * math.sin(t * 2.3 + phase))
        d = 1 if math.cos(t) >= 0 else -1                          # which way it's swimming
        X = round(X)
        body = [(X + 2 * d, Y, 0), (X + d, Y, 1), (X, Y, 0), (X - d, Y, 1), (X, Y + 1, 0), (X + d, Y + 1, 0)]
        fin = round(math.sin(now * 6 + phase))
        body += [(X - 2 * d, Y + (fin > 0), 0), (X - 3 * d, Y + (fin >= 0), 1)]
        for bx, by, k in body:
            px[(bx, by)] = (colors[k], 0.7)                         # just under the surface

    def draw_front(self, f, now, have, lit):
        """In front of everything but the petals: the stone lantern on the deck, and fireflies."""
        W, H, px = self.W, self.H, {}
        if "lantern" in have and self.lantern_ok:
            X0, Y0 = self.lantern_x, 2 * self.deck_top + 2 - len(LANTERN)
            colors = dict(self.col, L=GLOW if lit else WINDOW_DAY)
            px.update(sprite(LANTERN, X0, Y0, colors))
            if lit:                                                 # warm light pooling around it
                cx, cy = X0 + 3.5, Y0 + 4.5
                for X in range(int(cx - 9), int(cx + 10)):
                    for Y in range(int(cy - 8), int(cy + 9)):
                        d = math.hypot((X - cx) / 1.6, Y - cy)
                        if 2.5 < d < 8 and (X, Y) not in px:
                            px[(X, Y)] = (GLOW, 0.22 * (1 - d / 8) ** 1.5)
        if "fireflies" in have and lit:
            for x, y, ph, rate in self.flies:
                b = max(0.0, math.sin(now * rate + ph)) ** 3
                if b > 0.05:
                    X = round(x + 3 * math.sin(now * 0.31 * rate + ph))
                    Y = round(y + 2 * math.sin(now * 0.43 * rate + 2 * ph))
                    px[(X, Y)] = ((232, 255, 150), 0.95 * b)
        blit(f, px, W, H)
