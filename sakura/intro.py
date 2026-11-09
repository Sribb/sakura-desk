#!/usr/bin/env python3
"""sakura intro: a black screen, ASCII characters flying in from everywhere to spell your name,
a "continue to terminal" button, then a sakura wipe sweeps it all away and you're through.

    sakura-intro            play it now (anywhere)
    sakura-desk intro on    play it on every new Terminal window, before the desk appears
    sakura-desk intro off   stop that

Nothing else is usable until you continue: click the button, or press enter/space (ctrl-c too,
as a safety hatch). It must never stand in the way of a shell: any error just ends it.
"""
import math, os, random, re, select, signal, sys, termios, time, tty

FONT = {                       # 5 x 7 capitals and digits
    "A": (" ### ", "#   #", "#   #", "#####", "#   #", "#   #", "#   #"),
    "B": ("#### ", "#   #", "#   #", "#### ", "#   #", "#   #", "#### "),
    "C": (" ### ", "#   #", "#    ", "#    ", "#    ", "#   #", " ### "),
    "D": ("#### ", "#   #", "#   #", "#   #", "#   #", "#   #", "#### "),
    "E": ("#####", "#    ", "#    ", "#### ", "#    ", "#    ", "#####"),
    "F": ("#####", "#    ", "#    ", "#### ", "#    ", "#    ", "#    "),
    "G": (" ### ", "#   #", "#    ", "# ###", "#   #", "#   #", " ####"),
    "H": ("#   #", "#   #", "#   #", "#####", "#   #", "#   #", "#   #"),
    "I": (" ### ", "  #  ", "  #  ", "  #  ", "  #  ", "  #  ", " ### "),
    "J": ("  ###", "   # ", "   # ", "   # ", "   # ", "#  # ", " ##  "),
    "K": ("#   #", "#  # ", "# #  ", "##   ", "# #  ", "#  # ", "#   #"),
    "L": ("#    ", "#    ", "#    ", "#    ", "#    ", "#    ", "#####"),
    "M": ("#   #", "## ##", "# # #", "# # #", "#   #", "#   #", "#   #"),
    "N": ("#   #", "##  #", "# # #", "#  ##", "#   #", "#   #", "#   #"),
    "O": (" ### ", "#   #", "#   #", "#   #", "#   #", "#   #", " ### "),
    "P": ("#### ", "#   #", "#   #", "#### ", "#    ", "#    ", "#    "),
    "Q": (" ### ", "#   #", "#   #", "#   #", "# # #", "#  # ", " ## #"),
    "R": ("#### ", "#   #", "#   #", "#### ", "# #  ", "#  # ", "#   #"),
    "S": (" ### ", "#   #", "#    ", " ### ", "    #", "#   #", " ### "),
    "T": ("#####", "  #  ", "  #  ", "  #  ", "  #  ", "  #  ", "  #  "),
    "U": ("#   #", "#   #", "#   #", "#   #", "#   #", "#   #", " ### "),
    "V": ("#   #", "#   #", "#   #", "#   #", "#   #", " # # ", "  #  "),
    "W": ("#   #", "#   #", "#   #", "# # #", "# # #", "## ##", "#   #"),
    "X": ("#   #", "#   #", " # # ", "  #  ", " # # ", "#   #", "#   #"),
    "Y": ("#   #", "#   #", " # # ", "  #  ", "  #  ", "  #  ", "  #  "),
    "Z": ("#####", "    #", "   # ", "  #  ", " #   ", "#    ", "#####"),
    "0": (" ### ", "#   #", "#  ##", "# # #", "##  #", "#   #", " ### "),
    "1": ("  #  ", " ##  ", "  #  ", "  #  ", "  #  ", "  #  ", " ### "),
    "2": (" ### ", "#   #", "    #", "   # ", "  #  ", " #   ", "#####"),
    "3": ("#### ", "    #", "    #", " ### ", "    #", "    #", "#### "),
    "4": ("   # ", "  ## ", " # # ", "#  # ", "#####", "   # ", "   # "),
    "5": ("#####", "#    ", "#### ", "    #", "    #", "#   #", " ### "),
    "6": ("  ## ", " #   ", "#    ", "#### ", "#   #", "#   #", " ### "),
    "7": ("#####", "    #", "   # ", "  #  ", " #   ", " #   ", " #   "),
    "8": (" ### ", "#   #", "#   #", " ### ", "#   #", "#   #", " ### "),
    "9": (" ### ", "#   #", "#   #", " ####", "    #", "   # ", " ##  "),
}


def your_name():
    """Up to two words of your name in capitals: the settings' name, else your macOS name."""
    try:
        sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
        import config
        n = config.name()
    except Exception:
        n = os.environ.get("USER", "")
    return tuple(re.sub(r"[^A-Z0-9 ]", " ", n.upper()).split()[:2]) or ("SAKURA",)


NAME = your_name()
NOISE = "#$%&*+=-:;/\\|@?!<>^~0123456789abcdefghijklmnopqrstuvwxyz"
INK = "@#%&$" + "".join(NAME) + "@#%&"                                       # heavy glyphs read as solid letters
BLACK, WHITE = (0, 0, 0), (255, 250, 252)
PINKS = [(255, 236, 244), (250, 206, 224), (244, 182, 204), (232, 150, 184), (214, 122, 164)]
GOLD, DIM = (232, 192, 116), (90, 70, 84)
MOUSE = re.compile(rb"\x1b\[<(\d+);(\d+);(\d+)([Mm])")
BAND, WIPE = 12, 0.7                       # the sakura wipe: its width in cells, and seconds to cross


def mix(a, b, t):
    t = 0.0 if t < 0 else 1.0 if t > 1 else t
    return (round(a[0] + (b[0] - a[0]) * t), round(a[1] + (b[1] - a[1]) * t), round(a[2] + (b[2] - a[2]) * t))


def layout(W, H):
    """Where each cell of the big name goes: one line if it fits, else two; as large as fits.
    Each font pixel becomes sx columns by sy rows (cells are about twice as tall as wide)."""
    for lines in ((" ".join(NAME),), NAME):
        for sx, sy in ((3, 2), (2, 1), (1, 1)):
            cols = max(len(t) for t in lines) * 6 * sx - sx
            rows = len(lines) * 7 * sy + (len(lines) - 1) * 2 * sy
            if cols <= W - 4 and rows <= H - 8:
                cells, top = [], max(1, (H - rows - 6) // 2)
                for li, text in enumerate(lines):
                    left = (W - (len(text) * 6 * sx - sx)) // 2
                    for ci, ch in enumerate(text):
                        for fy, row in enumerate(FONT.get(ch, ("",) * 7)):
                            for fx, on in enumerate(row):
                                if on == "#":
                                    for dy in range(sy):
                                        for dx in range(sx):
                                            cells.append((left + (ci * 6 + fx) * sx + dx,
                                                          top + (li * 9 + fy) * sy + dy))
                return cells, top, top + rows
    return [], 0, 0


class Intro:
    def __init__(self, W, H, rng):
        self.W, self.H, self.rng = W, H, rng
        targets, self.top, self.bottom = layout(W, H)
        self.parts = []
        for i, (x, y) in enumerate(targets):
            a = rng.uniform(0, 2 * math.pi)                         # come in from all around the screen
            r = rng.uniform(0.6, 1.3) * max(W, H * 2)
            sx, sy = W / 2 + math.cos(a) * r * 0.6, H / 2 + math.sin(a) * r * 0.3
            if rng.random() < 0.5:                                  # or out of the scattered noise
                sx, sy = rng.uniform(0, W), rng.uniform(0, H)
            delay, dur = rng.uniform(0.0, 0.9), rng.uniform(1.0, 1.7)
            self.parts.append([sx, sy, x, y, delay, dur, rng.choice(INK), rng.uniform(0, 6.3)])
        bw = 28
        self.button = ((W - bw) // 2, self.bottom + 2, (W - bw) // 2 + bw - 1, self.bottom + 4)
        self.done_at, self.leave_at, self.petals = None, None, []

    def settled(self, t):
        return t > max((p[4] + p[5] for p in self.parts), default=0)

    def leave(self, t):
        """Continue: a sakura wipe. A band of petals sweeps across from the left; the name and the
        button blow apart into petals as it passes, and it leaves clean black behind it. No flash.
        (It was a gust of ~2,400 petals plus a full-screen flash: ~2 MB of colour codes in a second
        and a bit, more than Terminal can draw, so it lagged right after you continued.)"""
        if self.leave_at is None:
            self.leave_at = t
            rng = self.rng
            self.petals = [(y, rng.uniform(0, BAND), rng.choice("'`,.*"), rng.choice(PINKS), rng.uniform(0, 6.3))
                           for y in range(self.H) for _ in range(2)]

    def frame(self, t):
        W, H = self.W, self.H
        f = [[(" ", BLACK, BLACK)] * W for _ in range(H)]

        def put(x, y, ch, fg, bg=None):
            x, y = int(round(x)), int(round(y))
            if 0 <= x < W and 0 <= y < H:
                f[y][x] = (ch, fg, f[y][x][2] if bg is None else bg)

        for x, y, tx, ty, delay, dur, ch, ph in self.parts:
            u = min(1.0, max(0.0, (t - delay) / dur))
            e = 1 - (1 - u) ** 3                                    # ease out: fast, then gently home
            px, py = x + (tx - x) * e, y + (ty - y) * e
            shade = PINKS[min(4, int((ty - self.top) / max(1, self.bottom - self.top) * 5))]
            if u < 1:
                put(px, py, NOISE[int((t * 20 + ph * 7) % len(NOISE))], mix(DIM, shade, u))
            else:                                                   # home: glowing, a shimmer sweeping across
                sweep = math.exp(-((tx - (t - 2.6) * 60 % (W + 40) + 20) / 6) ** 2)
                put(tx, ty, ch, mix(shade, WHITE, sweep * 0.8), mix(BLACK, shade, 0.26 + 0.2 * sweep))
        if self.settled(t):
            if self.done_at is None:
                self.done_at = t
            a = min(1.0, (t - self.done_at) / 0.6)                  # the button fades in, then breathes
            pulse = 0.75 + 0.25 * math.sin((t - self.done_at) * 2.4)
            x0, y0, x1, y1 = self.button
            edge = mix(BLACK, mix(PINKS[3], GOLD, 0.25), a * pulse)
            label = "continue to terminal"
            for x in range(x0, x1 + 1):
                put(x, y0, "─", edge)
                put(x, y1, "─", edge)
            put(x0, y0, "╭", edge), put(x1, y0, "╮", edge), put(x0, y1, "╰", edge), put(x1, y1, "╯", edge)
            put(x0, y0 + 1, "│", edge), put(x1, y0 + 1, "│", edge)
            lx = x0 + (x1 - x0 + 1 - len(label)) // 2
            for i, ch in enumerate(label):
                put(lx + i, y0 + 1, ch, mix(BLACK, WHITE, a))
        if self.leave_at is not None:                               # the sakura wipe (see leave)
            u = min(1.0, (t - self.leave_at) / WIPE)
            e = 4 * u ** 3 if u < 0.5 else 1 - (2 - 2 * u) ** 3 / 2   # ease in and out
            front = -2 + (W + BAND + 4) * e                         # the band's leading edge
            tail, clean, spin = int(front - BAND), (" ", BLACK, BLACK), int((t - self.leave_at) * 14)
            for y in range(H):
                row = f[y]
                for x in range(max(0, min(W, tail))):
                    row[x] = clean                                  # swept away
                for x in range(max(0, tail), min(W, int(front) + 1)):
                    if row[x] != clean:                             # the name and button, blown into petals
                        row[x] = ("'`,.*"[(x * 7 + y * 3 + spin) % 5], PINKS[(x + y) % 5], BLACK)
            for y, off, ch, col, ph in self.petals:                 # and the band's own petals
                put(front - off + 1.5 * math.sin(u * 9 + ph), y + 0.6 * math.sin(u * 7 + ph), ch, col, BLACK)
            return f, tail > W
        return f, False


def sgr(fg, bg):
    return f"\x1b[38;2;{fg[0]};{fg[1]};{fg[2]};48;2;{bg[0]};{bg[1]};{bg[2]}m"


def render(frame, prev):
    out, style = [], None
    for y, row in enumerate(frame):
        if prev and prev[y] == row:
            continue
        last = -2
        for x, c in enumerate(row):
            if prev and prev[y][x] == c:
                continue
            if x != last + 1:
                out.append(f"\x1b[{y + 1};{x + 1}H")
            if (c[1], c[2]) != style:
                style = (c[1], c[2])
                out.append(sgr(c[1], c[2]))
            out.append(c[0])
            last = x
    return "".join(out)


def main():
    if not (os.isatty(0) and os.isatty(1)):
        return
    W, H = os.get_terminal_size()
    if W < 30 or H < 12:
        return
    fd, out = 0, sys.stdout
    old = termios.tcgetattr(fd)
    resized = [False]
    signal.signal(signal.SIGWINCH, lambda *_: resized.__setitem__(0, True))
    signal.signal(signal.SIGINT, signal.SIG_IGN)                    # ctrl-c arrives as a key instead
    intro, prev, start = Intro(W, H, random.Random()), None, time.monotonic()
    try:
        tty.setraw(fd)
        out.write("\x1b[?1049h\x1b[?25l\x1b[?1000h\x1b[?1006h\x1b[0m\x1b[2J")
        while True:
            t = time.monotonic() - start
            if resized[0]:                                          # re-lay it out, already assembled
                resized[0], prev = False, None
                W, H = os.get_terminal_size()
                if W < 30 or H < 12:
                    return
                intro = Intro(W, H, random.Random())
                for p in intro.parts:
                    p[4], p[5] = -10.0, 0.01
                out.write("\x1b[0m\x1b[2J")
            f, finished = intro.frame(t)
            out.write(render(f, prev))
            out.flush()
            prev = f
            if finished:
                return
            if select.select([fd], [], [], 1 / 30)[0]:
                data = os.read(fd, 1024)
                go = any(b in data for b in (b"\r", b"\n", b" ", b"\x03"))
                for m in MOUSE.finditer(data):                      # a click on the button
                    x0, y0, x1, y1 = intro.button
                    if m[4] == b"M" and int(m[1]) & 3 == 0 and x0 <= int(m[2]) - 1 <= x1 and y0 <= int(m[3]) - 1 <= y1:
                        go = True
                if go and intro.done_at is not None:
                    intro.leave(t)
                elif go:                                            # impatient: finish assembling first
                    for p in intro.parts:
                        p[4], p[5] = min(p[4], t - p[5]), p[5]
    finally:
        out.write("\x1b[?1000l\x1b[?1006l\x1b[0m\x1b[2J\x1b[?25h\x1b[?1049l")
        if not os.environ.get("TMUX"):                              # opening the desk: clear what the window held
            out.write("\x1b[H\x1b[2J")                              # before, so it doesn't flash up before tmux
        out.flush()
        termios.tcsetattr(fd, termios.TCSANOW, old)


if __name__ == "__main__":
    try:
        main()
    except Exception:                                               # never stand between you and a shell
        pass
