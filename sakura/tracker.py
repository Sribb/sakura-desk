#!/usr/bin/env python3
"""The fisherman's log: a daily habit tracker that lives in the sakura scene (click the fisherman).
Check off today's tasks, keep your streaks going, earn coins, spend them on things for the scene.

    coins   1 per task done, +2 for a perfect day, a bonus when a streak reaches 3/7/14/30/60/100 days
    mouse   click a day on the calendar, then its tasks; click a shop item to buy it; drag the
            window's edge to move it (right-drag the edge to resize)
    keys    arrows move · 1-9 check task N · tab calendar/tasks/shop · space check/buy · [ ] month
            · a add task · x remove task · q close

The day turns over at 4am, so a late night still counts as today. Data: ~/.config/sakura/tracker.json
"""
import calendar, datetime, json, os, re, select, signal, sys, termios, tty, unicodedata

PATH = os.environ.get("SAKURA_LOG") or os.path.expanduser("~/.config/sakura/tracker.json")
DEFAULT_TASKS = [("gym", "Gym"), ("study", "Study"), ("sleep", "Sleep 7h+"), ("water", "Water")]
try:                                                                # your own habits, from your settings
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import config
    DEFAULT_TASKS = [(re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-") or "task", t)
                     for t in config.get("fisherman.tasks", [])] or DEFAULT_TASKS
except Exception:
    pass
SHOP = [("lily", "lily pads & a lotus", 10), ("lantern", "stone lantern", 20), ("koi", "koi in the lake", 30),
        ("torii", "torii in the lake", 50)]
STREAKS = [("fireflies", "fireflies at dusk", 7), ("golden koi", "a golden koi", 14)]
MILESTONES = {3: 2, 7: 5, 14: 10, 30: 20, 60: 40, 100: 75}
ROLLOVER = 4
BG, INK, DIM, PINK, GOLD, GREEN, SEL = ((24, 20, 26), (232, 224, 230), (128, 116, 128), (244, 182, 204),
                                       (232, 192, 116), (150, 204, 120), (58, 40, 52))
MOUSE = re.compile(rb"\x1b\[<(\d+);(\d+);(\d+)([Mm])")


def today():
    return (datetime.datetime.now() - datetime.timedelta(hours=ROLLOVER)).date()


def load():
    try:
        with open(PATH) as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        d = {}
    d.setdefault("tasks", [{"id": i, "name": n} for i, n in DEFAULT_TASKS])
    d.setdefault("days", {})
    d.setdefault("owned", [])
    return d


def save(d):
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    tmp = PATH + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(d, fh, indent=1)
    os.replace(tmp, PATH)                                           # never a half-written log


def stats(d):
    """Coins, streaks (current and best per task) and what's unlocked, all worked out from the
    history, so un-checking something takes its coins back."""
    days, t = d["days"], today()
    first = min((datetime.date.fromisoformat(k) for k in days), default=t)
    ids = {x["id"] for x in d["tasks"]} | {i for v in days.values() for i in v}
    current = [x["id"] for x in d["tasks"]]
    streak, best, earned, day = dict.fromkeys(ids, 0), dict.fromkeys(ids, 0), 0, first
    while day <= t:
        done = set(days.get(day.isoformat(), []))
        for i in ids:
            if i in done:
                streak[i] += 1
                best[i] = max(best[i], streak[i])
                earned += 1 + MILESTONES.get(streak[i], 0)
            elif day < t:                                           # today isn't over yet
                streak[i] = 0
        if current and all(i in done for i in current):
            earned += 2
        day += datetime.timedelta(days=1)
    spent = sum(price for k, _, price in SHOP if k in d["owned"])
    top = max(best.values(), default=0)
    return dict(coins=earned - spent, streak=streak, best=best, top=top,
                unlocked=set(d["owned"]) | {k for k, _, need in STREAKS if top >= need})


def width(s):
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in s)


def sgr(fg, bg=BG, bold=False):
    return f"\x1b[{'1;' if bold else '0;'}38;2;{fg[0]};{fg[1]};{fg[2]};48;2;{bg[0]};{bg[1]};{bg[2]}m"


CELL = 6                                                            # calendar cell: 5 wide + a gap, 2 tall
DARK, SOME, EMPTY = (40, 26, 34), (132, 80, 108), (44, 37, 47)


class Log:
    def __init__(self):
        self.d, self.sel, self.msg, self.prompt, self.acts = load(), 0, "", None, []
        self.day, self.focus = today(), "tasks"

    def items(self):
        """Everything selectable, in screen order: tasks, then the shop."""
        return [("task", x["id"]) for x in self.d["tasks"]] + [("shop", k) for k, _, _ in SHOP]

    def activate(self, item):
        kind, key = item
        s = stats(self.d)
        if kind == "task":
            if self.day > today():
                self.msg = "that day hasn't happened yet"
                return
            done = self.d["days"].setdefault(self.day.isoformat(), [])
            if key in done:
                done.remove(key)
            else:
                done.append(key)
            self.msg = ""
        elif key in self.d["owned"]:
            self.msg = "you already have that one"
        else:
            name, price = next((n, p) for k, n, p in SHOP if k == key)
            if s["coins"] >= price:
                self.d["owned"].append(key)
                self.msg = f"bought {name}! look for it in the scene"
            else:
                self.msg = f"{price - s['coins']} more coins for {name}"
        save(self.d)

    def screen(self, W, H):
        """The whole window as a grid of (char, fg, bg, bold), plus the clickable spots."""
        g, acts, s = [[(" ", INK, BG, False)] * W for _ in range(H)], [], stats(self.d)
        sel = self.items()[self.sel] if self.focus != "cal" and self.items() else None

        def text(x, y, t, fg=INK, bg=BG, bold=False, act=None):
            x0 = x
            for ch in t:
                if 0 <= y < H and 0 <= x < W:
                    g[y][x] = (ch, fg, bg, bold)
                    if width(ch) == 2 and x + 1 < W:
                        x += 1
                        g[y][x] = ("", fg, bg, bold)
                x += 1
            if act:
                acts.append((y, x0, x - 1, act))

        coins = f"◆ {s['coins']} coins "
        text(0, 0, " 釣 the fisherman's log", PINK, bold=True)
        text(W - width(coins), 0, coins, GOLD, bold=True)
        text(0, 1, "─" * W, DIM)
        t0, ids = today(), [x["id"] for x in self.d["tasks"]]
        n, month, cx = len(ids) or 1, self.day.replace(day=1), 2
        text(cx, 2, " ‹ ", PINK, act=("month", -1))
        text(cx + 3, 2, f"{month:%B %Y}".center(CELL * 7 - 7), INK, bold=True)
        text(cx + CELL * 7 - 4, 2, " › ", PINK, act=("month", 1))
        for i, wd in enumerate(("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")):
            text(cx + i * CELL + 1, 3, wd, DIM)
        first, ndays = calendar.monthrange(month.year, month.month)
        for k in range(ndays):                                      # each day a tile, coloured by progress
            day = month + datetime.timedelta(days=k)
            x, y = cx + (first + k) % 7 * CELL, 4 + (first + k) // 7 * 2
            got = len(set(self.d["days"].get(day.isoformat(), [])) & set(ids))
            bg, fg = ((BG, DIM) if day > t0 else (PINK, DARK) if got >= n else (SOME, INK) if got
                      else (EMPTY, DIM))
            if day == self.day:
                bg, fg = GOLD, DARK
            fill = round(got / n * 4) if day <= t0 else 0
            text(x, y, f" {day.day:>2}  ", fg, bg, day == t0, act=("day", day))
            text(x, y + 1, " ", fg, bg, act=("day", day))
            if day <= t0:                                           # a little progress bar
                text(x + 1, y + 1, "━" * fill, fg if day == self.day or got >= n else PINK, bg)
                text(x + 1 + fill, y + 1, "─" * (4 - fill), fg if day == self.day else DIM, bg)
        px = cx + CELL * 7 + 2                                      # the chosen day's tasks, beside it
        label = ("today" if self.day == t0 else "yesterday" if (t0 - self.day).days == 1 else
                 f"{(t0 - self.day).days} days ago" if self.day < t0 else "not yet")
        text(px, 2, f"{self.day:%a %b} {self.day.day}", INK, bold=True)
        text(px + width(f"{self.day:%a %b} {self.day.day}"), 2, f" · {label}", DIM)
        done = set(self.d["days"].get(self.day.isoformat(), []))
        for i, x in enumerate(self.d["tasks"][:12]):
            ok, st = x["id"] in done, s["streak"].get(x["id"], 0)
            bg = SEL if sel == ("task", x["id"]) else BG
            row = f"{i + 1:>2} {'✓' if ok else '○'} {x['name'][:14]:<14} "
            text(px, 4 + i, row, GREEN if ok else INK if self.day <= t0 else DIM, bg, ok, act=("task", x["id"]))
            text(px + len(row), 4 + i, f"{st}d streak" if st else "", PINK, bg)
        ry = 4 + min(12, len(self.d["tasks"])) + 1
        text(px, ry, "streak rewards", GOLD, bold=True)
        text(px + 15, ry, f"best {s['top']}d", DIM)
        for j, (k, name, need) in enumerate(STREAKS):
            got = k in s["unlocked"]
            text(px, ry + 1 + j, f"{name:<18}", INK if got else DIM)
            text(px + 18, ry + 1 + j, "✓" if got else f"{min(s['top'], need)}/{need}", GREEN if got else DIM, bold=got)
        sy = 4 + 12 + 1                                             # the shop, under the calendar
        text(cx, sy, "shop", GOLD, bold=True)
        text(cx + 5, sy, " 1 coin a task · +2 a perfect day · streak bonuses at 3/7/14/30 days", DIM)
        for j, (k, name, price) in enumerate(SHOP):
            have, can = k in self.d["owned"], s["coins"] >= price
            x, y = cx + (j % 2) * (W // 2), sy + 1 + j // 2
            bg = SEL if sel == ("shop", k) else BG
            text(x, y, f"{name:<21}{price:>3} ◆ ", INK if have or can else DIM, bg, act=("shop", k))
            text(x + 27, y, "owned ✓" if have else "buy" if can else "", GREEN if have else PINK, bg, True)
        foot = (self.prompt[0] + self.prompt[1] + "▏") if self.prompt else self.msg or (
            "click a day, then its tasks · 1-9 check · [ ] month · a add · x remove · q close")
        text(1, H - 1, foot[:W - 2], GOLD if self.prompt else PINK if self.msg else DIM)
        self.acts = acts
        return g

    def draw(self, out):
        W, H = os.get_terminal_size()
        buf, style = ["\x1b[H"], None
        for y, row in enumerate(self.screen(W, H)):
            buf.append(f"\x1b[{y + 1};1H")
            for ch, fg, bg, bold in row:
                if ch == "":
                    continue
                if (fg, bg, bold) != style:
                    style = (fg, bg, bold)
                    buf.append(sgr(fg, bg, bold))
                buf.append(ch)
        out.write("".join(buf) + "\x1b[0m")
        out.flush()

    def move(self, days):
        self.day += datetime.timedelta(days=days)
        self.focus = "cal"

    def key(self, data):
        """Returns False to close."""
        if self.prompt:
            return self.typing(data)
        m = MOUSE.match(data)
        if m:
            if m[4] == b"M" and int(m[1]) & 3 == 0 and not int(m[1]) & (32 | 64):
                X, Y = int(m[2]) - 1, int(m[3]) - 1
                for y, x0, x1, act in self.acts:
                    if y == Y and x0 <= X <= x1:
                        self.click(act)
                        break
            return True
        items, n = self.items(), len(self.items())
        tasks = sum(1 for k, _ in items if k == "task")
        if data in (b"q", b"Q", b"\x1b", b"\x03"):
            return False
        if data == b"\t":
            self.focus = {"cal": "tasks", "tasks": "shop", "shop": "cal"}[self.focus]
            self.sel = 0 if self.focus == "tasks" else tasks if self.focus == "shop" else self.sel
        elif data in (b"[", b"<"):
            self.click(("month", -1))
        elif data in (b"]", b">"):
            self.click(("month", 1))
        elif data.isdigit() and 1 <= int(data) <= tasks:
            self.sel, self.focus = int(data) - 1, "tasks"
            self.activate(items[self.sel])
        elif self.focus == "cal" and data in (b"\x1b[D", b"\x1b[C", b"\x1b[A", b"\x1b[B", b"h", b"l", b"k", b"j"):
            self.move({b"\x1b[D": -1, b"h": -1, b"\x1b[C": 1, b"l": 1, b"\x1b[A": -7, b"k": -7}.get(data, 7))
        elif data in (b"\x1b[A", b"k", b"\x1b[B", b"j") and n:
            lo, hi = (0, tasks) if self.focus == "tasks" else (tasks, n)
            if hi > lo:
                self.sel = lo + (self.sel - lo + (-1 if data in (b"\x1b[A", b"k") else 1)) % (hi - lo)
        elif data in (b"\x1b[D", b"\x1b[C"):
            self.move(-1 if data == b"\x1b[D" else 1)
        elif data in (b" ", b"\r", b"\n"):
            if self.focus == "cal":
                self.focus, self.sel = "tasks", 0
            elif n:
                self.activate(items[self.sel])
        elif data == b"a":
            self.prompt = ["new task: ", ""]
        elif data == b"x" and n and items[self.sel][0] == "task":
            name = next(x["name"] for x in self.d["tasks"] if x["id"] == items[self.sel][1])
            self.prompt = [f"remove {name}? (y/n) ", "", "remove"]
        return True

    def click(self, act):
        kind, val = act
        if kind == "day":
            self.day, self.focus = val, "cal"
        elif kind == "month":
            m = self.day.replace(day=1) + datetime.timedelta(days=32 if val > 0 else -1)
            self.day, self.focus = m.replace(day=min(self.day.day, calendar.monthrange(m.year, m.month)[1])), "cal"
        else:
            self.sel, self.focus = self.items().index(act), "tasks" if kind == "task" else "shop"
            self.activate(act)

    def typing(self, data):
        if self.prompt[2:] == ["remove"]:
            if data in (b"y", b"Y"):
                key = self.items()[self.sel][1]
                self.d["tasks"] = [x for x in self.d["tasks"] if x["id"] != key]
                self.sel = max(0, min(self.sel, len(self.items()) - 1))
                save(self.d)                                        # its history (and coins) stay
            self.prompt = None
            return True
        if data in (b"\r", b"\n"):
            name = self.prompt[1].strip()
            if name:
                key = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "task"
                while key in {x["id"] for x in self.d["tasks"]}:
                    key += "+"
                self.d["tasks"].append({"id": key, "name": name})
                save(self.d)
            self.prompt = None
        elif data in (b"\x1b", b"\x03"):
            self.prompt = None
        elif data in (b"\x7f", b"\x08"):
            self.prompt[1] = self.prompt[1][:-1]
        else:
            text = data.decode("utf-8", "replace")
            self.prompt[1] += "".join(ch for ch in text if ch.isprintable())[:30 - len(self.prompt[1])]
        return True


def main():
    if not sys.stdin.isatty():
        print(json.dumps({k: (sorted(v) if isinstance(v, set) else v) for k, v in stats(load()).items()}))
        return
    fd, out, log, resized = sys.stdin.fileno(), sys.stdout, Log(), [False]
    signal.signal(signal.SIGWINCH, lambda *_: resized.__setitem__(0, True))   # right-drag resizes the window
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        out.write("\x1b[?25l\x1b[?1000h\x1b[?1006h\x1b[2J")
        log.draw(out)
        while True:
            if not select.select([fd], [], [], 0.25)[0]:
                if resized[0]:
                    resized[0] = False
                    out.write("\x1b[0m\x1b[2J")
                    log.draw(out)
                continue
            data = os.read(fd, 1024)
            for chunk in re.findall(rb"\x1b\[<\d+;\d+;\d+[Mm]|\x1b\[[0-9;]*[A-Za-z~]|\x1b|[\x00-\x7f]|[\xc0-\xff][\x80-\xbf]*", data):
                if not log.key(chunk):
                    return
            log.draw(out)
    finally:
        out.write("\x1b[?1000l\x1b[?1006l\x1b[0m\x1b[2J\x1b[?25h")
        out.flush()
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


if __name__ == "__main__":
    main()
