#!/usr/bin/env python3
"""sakura constellation lock: trace your secret shape through the stars to wake the night screen.

    sakura-desk constellation          set (or change) your shape: trace it twice
    sakura-desk constellation clear    remove it (any key wakes the night screen again)
    sakura-desk constellation status   is one set?
    sakura-desk unlock                 wake every sleeping desk window, from any terminal

Nine unlabeled stars, pattern-lock style: drag through them in one stroke, or tap them one at a
time (it checks a moment after your last tap; enter checks right away, esc starts over). A star
can come up again later in the shape, just not twice in a row. At least 4 stars.

A privacy curtain, not security: the shape is stored salted and hashed (PBKDF2) in
~/.config/sakura/constellation.json, `sakura-desk unlock` from any other terminal always gets you
in, and like the rest of the night screen, any error just wakes the window.
"""
import hashlib, hmac, json, math, os, re, select, signal, sys, termios, time, tty

HERE = os.path.dirname(os.path.realpath(__file__))
PATH = os.environ.get("SAKURA_CONSTELLATION") or os.path.expanduser("~/.config/sakura/constellation.json")
STATE = os.environ.get("SAKURA_STATE") or os.path.expanduser("~/.cache/sakura")
UNLOCK = os.path.join(STATE, "unlock")                       # touched by `sakura-desk unlock`
ROUNDS, MIN_STARS, TAP_WAIT, REVEAL = 120_000, 4, 1.4, 20.0
# A 3 x 3 field, each star nudged off the grid (in grid steps) so it reads as a sky, not a keypad.
JITTER = ((-.10, .12), (.08, -.16), (.16, .10), (-.04, -.08), (.12, .18), (-.18, .04),
          (.10, -.12), (-.12, .16), (.06, -.04))
STAR_DIM, STAR_LIT, LINE = (178, 190, 226), (255, 226, 160), (240, 196, 132)
WRONG, RIGHT, NIGHT = (255, 120, 132), (255, 248, 236), (6, 6, 16)
MOUSE = re.compile(rb"\x1b\[<(\d+);(\d+);(\d+)([Mm])")


def mix(a, b, t):
    t = 0.0 if t < 0 else 1.0 if t > 1 else t
    return (round(a[0] + (b[0] - a[0]) * t), round(a[1] + (b[1] - a[1]) * t), round(a[2] + (b[2] - a[2]) * t))


def cell_px(c):
    ch, fg, bg = c
    return (bg, fg) if ch == "▄" else (fg, bg) if ch == "▀" else (bg, bg)


def px_cell(top, bot):                                       # two stacked pixels: always ▄ (see art.px_cell)
    return (" ", top, top) if top == bot else ("▄", bot, top)


# ---- the stored shape ----------------------------------------------------------------------------
def _digest(path, salt):
    return hashlib.pbkdf2_hmac("sha256", ",".join(map(str, path)).encode(), salt, ROUNDS).hex()


def load():
    """The stored lock, or None when there isn't a (readable) one: then nothing is locked."""
    try:
        with open(PATH) as fh:
            d = json.load(fh)
        if isinstance(d, dict) and isinstance(d.get("hash"), str) and isinstance(d.get("salt"), str):
            bytes.fromhex(d["salt"])
            return d
    except (OSError, ValueError, TypeError):
        pass
    return None


def save(path):
    salt = os.urandom(16)
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    tmp = PATH + ".tmp"
    with open(tmp, "w") as fh:
        json.dump({"salt": salt.hex(), "hash": _digest(path, salt), "stars": len(path)}, fh)
    os.chmod(tmp, 0o600)
    os.replace(tmp, PATH)


def matches(path, lock=None):
    lock = lock or load()
    if not lock or len(path) < MIN_STARS:
        return False
    return hmac.compare_digest(_digest(path, bytes.fromhex(lock["salt"])), lock["hash"])


def unlocked_since(t):
    """Has `sakura-desk unlock` been run since wall-clock time t?"""
    try:
        return os.stat(UNLOCK).st_mtime > t
    except OSError:
        return False


# ---- the star field ------------------------------------------------------------------------------
class Field:
    """Nine stars in a cell rectangle, the path traced through them, and how it's going."""

    def __init__(self, x0, y0, x1, y1):
        self.place(x0, y0, x1, y1)
        self.path, self.ptr, self.down, self.grew = [], None, False, 0
        self.state, self.state_at, self.released_at, self.touched_at = "idle", 0.0, None, -1e9

    def place(self, x0, y0, x1, y1):
        sx, sy = (x1 - x0) / 2, (y1 - y0) / 2
        self.stars = [(min(x1, max(x0, round(x0 + (i % 3 + dx) * sx))), min(y1, max(y0, round(y0 + (i // 3 + dy) * sy))))
                      for i, (dx, dy) in enumerate(JITTER)]
        self.rect = (x0, y0, x1, y1)

    def hit(self, x, y):
        best = None
        for i, (sx, sy) in enumerate(self.stars):
            d = (x - sx) ** 2 + (2 * (y - sy)) ** 2               # cells are about twice as tall as wide
            if abs(x - sx) <= 3 and abs(y - sy) <= 1 and (best is None or d < best[0]):
                best = (d, i)
        return None if best is None else best[1]

    def add(self, i):
        if i is not None and (not self.path or self.path[-1] != i):
            self.path.append(i)
            self.grew += 1

    def clear(self):
        self.path, self.ptr, self.down, self.released_at = [], None, False, None
        if self.state != "ok":
            self.state = "idle"

    def mouse(self, b, x, y, press, now):
        """One SGR mouse report (x, y 0-based). True when a stroke just finished and wants checking."""
        self.touched_at = now
        if self.state == "ok" or b & 64:                         # done, or the scroll wheel
            return False
        if self.state == "wrong":
            self.state = "idle"
            self.path = []
        if press and not b & 32 and b & 3 == 0:                  # left button down
            self.down, self.grew, self.ptr, self.released_at = True, 0, (x, y), None
            self.add(self.hit(x, y))
        elif press and b & 32 and self.down:                     # dragging with it held
            self.ptr = (x, y)
            self.add(self.hit(x, y))
        elif not press and self.down:                            # let go
            self.down, self.ptr, self.released_at = False, None, now
            return self.grew >= 2                                # one stroke through stars: check now
        return False

    def due(self, now):
        """Tapped stars one at a time and then stopped: time to check."""
        return bool(self.path) and not self.down and self.released_at is not None and \
            now - self.released_at > TAP_WAIT and self.state == "idle"

    def judge(self, ok, now):
        self.state, self.state_at, self.released_at, self.ptr, self.down = ("ok" if ok else "wrong"), now, None, None, False

    def settle(self, now):
        """After a wrong shape has flashed red for a moment, start over."""
        if self.state == "wrong" and now - self.state_at > 0.9:
            self.state, self.path = "idle", []

    # drawing ------------------------------------------------------------------------------------
    def colour(self):
        return {"wrong": WRONG, "ok": RIGHT}.get(self.state, LINE)

    def line(self, f, a, b, col):
        """A one-pixel line between two cells' centres, in half-block pixels (2 per cell)."""
        H, W = len(f), len(f[0])
        (x0, y0), (x1, y1) = (a[0], 2 * a[1] + 1), (b[0], 2 * b[1] + 1)
        n = max(abs(x1 - x0), abs(y1 - y0), 1)
        for k in range(n + 1):
            x, y = round(x0 + (x1 - x0) * k / n), round(y0 + (y1 - y0) * k / n)
            if 0 <= x < W and 0 <= y // 2 < H and f[y // 2][x][0] in (" ", "▄"):
                t, bt = cell_px(f[y // 2][x])
                t, bt = (col, bt) if y % 2 == 0 else (t, col)
                f[y // 2][x] = px_cell(t, bt)

    def draw(self, f, now, bright=1.0):
        """The lines traced so far, then the stars on top. `bright` 0..1: faint sky stars → the lock."""
        H, W = len(f), len(f[0])
        col = self.colour()
        if self.state == "ok":
            col = mix(LINE, RIGHT, 0.5 + 0.5 * math.sin((now - self.state_at) * 18))
        pts = [self.stars[i] for i in self.path] + ([self.ptr] if self.down and self.ptr and self.path else [])
        for a, b in zip(pts, pts[1:]):
            self.line(f, a, b, col)
        on = set(self.path)
        for i, (x, y) in enumerate(self.stars):
            if not (0 <= y < H and 0 <= x < W):
                continue
            tw = 0.5 + 0.5 * math.sin(now * 1.6 + i * 2.3)
            c, g = (col, "✸") if i in on else (mix(f[y][x][2], STAR_DIM, 0.55 + 0.45 * bright * (0.6 + 0.4 * tw)), "✦")
            glow = (0.10 + 0.08 * tw) * bright * (1.6 if i in on else 1.0)
            for dx in (-1, 1):                                   # a faint glow either side
                if 0 <= x + dx < W:
                    ch, fg, bg = f[y][x + dx]
                    f[y][x + dx] = (ch, fg, mix(bg, c, glow * 0.6)) if ch == " " else (ch, mix(fg, c, glow), mix(bg, c, glow))
            f[y][x] = (g, c, mix(f[y][x][2], c, glow))


# ---- reading input ---------------------------------------------------------------------------------
def events(buf):
    """Split raw input into ([(kind, data)], leftover). kind: "mouse" (b, x, y, press) or "key" bytes.
    A mouse report cut off at the end of a read stays in leftover for the next one."""
    out, i = [], 0
    while i < len(buf):
        if buf[i] == 0x1b:
            m = MOUSE.match(buf, i)
            if m:
                out.append(("mouse", (int(m[1]), int(m[2]) - 1, int(m[3]) - 1, m[4] == b"M")))
                i = m.end()
                continue
            tail = buf[i:]
            if re.fullmatch(rb"\x1b\[(<[\d;]*)?", tail):      # an unfinished report: wait for the rest
                return out, tail                                   # (a lone esc is just the esc key)
            m = re.match(rb"\x1b\[[\d;?<]*[ -/]*[@-~]|\x1bO.|\x1b.", buf[i:], re.S)
            seq = m.group(0) if m else buf[i:i + 1]
            out.append(("key", b"\x1b" if seq == b"\x1b" else seq))
            i += len(seq)
            continue
        out.append(("key", buf[i:i + 1]))
        i += 1
    return out, b""


class Lock:
    """The constellation lock on the night screen (dormant.py): where the stars sit, what they do."""

    def __init__(self, W, H, lock):
        self.lock, self.buf, self.started = lock, b"", time.time()
        fw, fh = max(12, min(54, W - 8)), max(6, min(16, round(H * 0.45), H - 8))
        x0 = W - fw - 6 if W >= 120 else (W - fw) // 2               # up in the sky, beside the clock
        y0 = 2 if W >= 120 else max(2, (H - fh) // 2 - 1)            # (centred when the window is small)
        self.field = Field(x0, y0, x0 + fw, y0 + fh)

    def revealed(self, now):
        return now - self.field.touched_at < REVEAL

    def hint(self, now):
        f = self.field
        if f.state == "wrong":
            return "not that one"
        if f.state == "ok":
            return ""
        return "trace your constellation" if self.revealed(now) else "trace your constellation to come back"

    def feed(self, data, now):
        """Raw input from the night screen."""
        evs, self.buf = events(self.buf + data)
        for kind, d in evs:
            if kind == "mouse":
                if self.field.mouse(*d, now):
                    self.check(now)
            else:
                self.field.touched_at = now
                if d in (b"\r", b"\n"):
                    self.check(now)
                elif d in (b"\x1b", b"\x7f", b"\x08"):
                    self.field.clear()

    def check(self, now):
        f = self.field
        if f.state != "idle" or not f.path:
            return
        f.judge(matches(f.path, self.lock), now)

    def tick(self, now):
        f = self.field
        if f.due(now):
            self.check(now)
        f.settle(now)

    def done(self, now):
        """True once the right shape has had its moment of glow."""
        return self.field.state == "ok" and now - self.field.state_at > 0.55

    def draw(self, f, now):
        r = self.revealed(now)
        if r:                                                        # the room goes dark around the stars
            for row in f:
                for x, (ch, fg, bg) in enumerate(row):
                    row[x] = (ch, mix(fg, NIGHT, 0.55), mix(bg, NIGHT, 0.55))
        self.field.draw(f, now, 1.0 if r else 0.45)


# ---- setting it: `sakura-desk constellation` -----------------------------------------------------
def setup():
    if not (os.isatty(0) and os.isatty(1)):
        print("run this in a terminal")
        return 1
    sys.path.insert(0, HERE)
    from dormant import render                                       # the night screen's own renderer
    fd, out = 0, sys.stdout
    old = termios.tcgetattr(fd)
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    first, msg, msg_col, buf, result = None, "", STAR_DIM, b"", None
    W, H = os.get_terminal_size()
    field, prev = None, None
    try:
        tty.setraw(fd)
        out.write("\x1b[?1049h\x1b[?25l\x1b[?1000h\x1b[?1002h\x1b[?1006h\x1b[0m\x1b[2J")
        while result is None:
            now = time.monotonic()
            W, H = os.get_terminal_size()
            if W < 30 or H < 14:
                out.write("\x1b[H\x1b[0mmake the window bigger (esc to cancel)\x1b[K")
                out.flush()
            else:
                fw, fh = min(54, W - 8), min(16, H - 9)
                rect = ((W - fw) // 2, 4, (W - fw) // 2 + fw, 4 + fh)
                if field is None or field.rect != rect:
                    field, prev = (field or Field(*rect)), None
                    field.place(*rect)
                    out.write("\x1b[0m\x1b[2J")
                field.settle(now)                                       # a wrong shape: red, then cleared
                frame = [[(" ", c, c)] * W for c in (mix((4, 4, 14), (20, 18, 46), y / max(1, H - 1)) for y in range(H))]
                field.draw(frame, now, 1.0)
                title = "draw your constellation" if first is None else "once more, to confirm"
                sub = f"drag or tap through at least {MIN_STARS} stars · enter when done · esc to cancel"
                for y, (text, col) in enumerate(((title, STAR_LIT), (sub, mix(STAR_DIM, NIGHT, 0.3)))):
                    for i, ch in enumerate(text[:W]):
                        frame[1 + y][(W - len(text)) // 2 + i] = (ch, col, frame[1 + y][0][2])
                for i, ch in enumerate(msg[:W]):
                    frame[min(H - 2, rect[3] + 2)][(W - len(msg)) // 2 + i] = (ch, msg_col, frame[0][0][2])
                out.write(render(frame, prev))
                out.flush()
                prev = frame
            data = os.read(fd, 1024) if select.select([fd], [], [], 1 / 20)[0] else b""
            evs, buf = events(buf + data)
            if field is not None and field.due(time.monotonic()):         # tapped, then stopped: check
                evs.append(("key", b"\r"))
            for kind, d in evs:
                if field is None:
                    if kind == "key" and d in (b"\x1b", b"q", b"\x03"):
                        result = False
                    continue
                if kind == "mouse":
                    if field.mouse(*d, time.monotonic()):
                        d, kind = b"\r", "key"
                    else:
                        continue
                if d in (b"\x1b", b"\x03", b"q"):
                    result = False
                elif d in (b"\x7f", b"\x08"):
                    field.clear()
                elif d in (b"\r", b"\n") and field.path and field.state == "idle":
                    path, t = list(field.path), time.monotonic()
                    if len(path) < MIN_STARS:
                        field.judge(False, t)
                        msg, msg_col = f"at least {MIN_STARS} stars", WRONG
                    elif first is None:
                        first, msg, msg_col = path, "", STAR_DIM
                        field.clear()
                    elif path == first:
                        field.judge(True, t)
                        result = True
                    else:
                        field.judge(False, t)
                        first, msg, msg_col = None, "those didn't match: start over", WRONG
        if result:
            save(first)
            frame = prev
            end = time.monotonic() + 0.8
            while time.monotonic() < end and frame:
                f2 = [list(r) for r in frame]
                field.draw(f2, time.monotonic(), 1.0)
                out.write(render(f2, frame))
                out.flush()
                frame = f2
                time.sleep(1 / 30)
    finally:
        out.write("\x1b[?1000l\x1b[?1002l\x1b[?1006l\x1b[0m\x1b[2J\x1b[?25h\x1b[?1049l")
        out.flush()
        termios.tcsetattr(fd, termios.TCSANOW, old)
    print("constellation set ✦  (the night screen now wakes only for it; 'sakura-desk unlock' from any "
          "terminal always works)" if result else "left it as it was")
    return 0


def cli(args):
    a = args[0] if args else "set"
    if a == "set":
        return setup()
    if a == "clear":
        try:
            os.remove(PATH)
        except OSError:
            pass
        print("constellation cleared: any key wakes the night screen again")
        return 0
    if a == "status":
        print("constellation: set" if load() else "constellation: not set (sakura-desk constellation to set one)")
        return 0
    if a == "unlock":
        os.makedirs(STATE, exist_ok=True)
        with open(UNLOCK, "w"):
            pass
        os.utime(UNLOCK)
        print("unlocked: sleeping desk windows are waking up")
        return 0
    print("usage: sakura-desk constellation [set | clear | status] · sakura-desk unlock", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
