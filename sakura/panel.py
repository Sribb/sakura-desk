"""A tiny toolkit for the desk's popup panels (dev tools, media, projects): a raw terminal, rows of
coloured text, clickable [ buttons ] and keys. Panels are small, so each tick repaints the whole
thing (no flicker: every row is overwritten in place, never cleared first).

    p = Panel()
    p.run(build, act, key)    build(p, W, H) adds rows with p.line(...); act(action) / key(ch) return
                              "close" to close the panel. q, esc and ctrl-c close it (quit_keys).
"""
import os, re, select, signal, sys, termios, time, tty, unicodedata

BG, RULE = (28, 20, 25), (64, 46, 56)
INK, DIM, FAINT = (236, 224, 230), (150, 134, 144), (98, 84, 94)
GOLD, GREEN, RED, AMBER = (232, 192, 116), (155, 227, 165), (255, 138, 138), (242, 211, 126)
PINK, MINT, LILAC, SKY = (244, 182, 204), (168, 216, 200), (200, 182, 255), (150, 196, 240)
MOUSE = re.compile(rb"\x1b\[<(\d+);(\d+);(\d+)([Mm])")


def width(text):
    return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 0 if unicodedata.combining(c) else 1
               for c in text)


def clip(text, n):
    """At most n columns of text, with … when it's cut."""
    if width(text) <= n:
        return text
    out, w = "", 0
    for c in text:
        cw = width(c)
        if w + cw > n - 1:
            break
        out, w = out + c, w + cw
    return out + "…"


def ago(t, now=None):
    if not t:
        return ""
    s = max(0, int((now or time.time()) - t))
    return "just now" if s < 45 else f"{s // 60}m ago" if s < 3600 else f"{s // 3600}h ago" if s < 86400 else f"{s // 86400}d ago"


def button(label, colour, action):
    return (f"[ {label} ]", colour, action)


class Panel:
    def __init__(self):
        self.rows, self.hits, self.note, self.note_col, self.note_at = [], [], "", DIM, 0.0

    def line(self, *segs):
        """One row: segments of (text, colour) or (text, colour, action) for something clickable."""
        self.rows.append([s for s in segs if s])

    def rule(self, W):
        self.rows.append([(" " + "─" * max(0, W - 2), RULE)])

    def say(self, text, colour=DIM):
        """A short message on the panel's bottom row for a few seconds."""
        self.note, self.note_col, self.note_at = text, colour, time.monotonic()

    def paint(self, out, W, H):
        if self.note and time.monotonic() - self.note_at < 4:
            while len(self.rows) < H - 1:
                self.rows.append([])
            self.rows[H - 1:] = [[(" " + self.note, self.note_col)]]
        buf, bg = [], f"\x1b[48;2;{BG[0]};{BG[1]};{BG[2]}m"
        self.hits = []
        for y in range(H):
            buf.append(f"\x1b[{y + 1};1H{bg}")
            x = 0
            for seg in (self.rows[y] if y < len(self.rows) else []):
                if x >= W:
                    break
                text = clip(seg[0], W - x)
                if not text:
                    continue
                c = seg[1]
                buf.append(f"\x1b[38;2;{c[0]};{c[1]};{c[2]}m{text}")
                if len(seg) > 2 and seg[2] is not None:
                    self.hits.append((y, x, x + width(text) - 1, seg[2]))
                x += width(text)
            buf.append(" " * max(0, W - x))
        out.write("".join(buf) + "\x1b[0m")
        out.flush()

    def click(self, x, y):
        for hy, x0, x1, action in self.hits:
            if hy == y and x0 <= x <= x1:
                return action
        return None

    def run(self, build, act, key=None, fps=4, quit_keys=(b"q", b"\x1b", b"\x03")):
        if not (os.isatty(0) and os.isatty(1)):
            return
        fd, out = 0, sys.stdout
        old = termios.tcgetattr(fd)
        signal.signal(signal.SIGINT, signal.SIG_IGN)                # ctrl-c arrives as a key: close
        try:
            tty.setraw(fd)
            out.write("\x1b[?1049h\x1b[?25l\x1b[?1000h\x1b[?1006h\x1b[2J")
            while True:
                W, H = os.get_terminal_size()
                self.rows = []
                build(self, W, H)
                self.paint(out, W, H)
                if not select.select([fd], [], [], 1 / fps)[0]:
                    continue
                data = os.read(fd, 1024)
                for m in MOUSE.finditer(data):                      # left clicks on buttons
                    b = int(m[1])
                    if b & 64 and key and m[4] == b"M":             # the scroll wheel: up / down
                        if key("up" if b & 1 == 0 else "down") == "close":
                            return
                    elif m[4] == b"M" and b & 3 == 0 and not b & 96:
                        a = self.click(int(m[2]) - 1, int(m[3]) - 1)
                        if a is not None and act(a) == "close":
                            return
                keys = MOUSE.sub(b"", data)
                if keys in quit_keys:
                    return
                if key and keys and not keys.startswith(b"\x1b"):
                    for ch in keys.decode("utf-8", "ignore"):
                        if key(ch) == "close":
                            return
                elif key and keys.startswith(b"\x1b["):                # arrows: up / down
                    if key({b"\x1b[A": "up", b"\x1b[B": "down"}.get(keys[:3], "")) == "close":
                        return
        finally:
            out.write("\x1b[?1000l\x1b[?1006l\x1b[0m\x1b[2J\x1b[?25h\x1b[?1049l")
            out.flush()
            termios.tcsetattr(fd, termios.TCSANOW, old)
