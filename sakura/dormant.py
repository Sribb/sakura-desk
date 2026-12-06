#!/usr/bin/env python3
"""sakura dormant: the night screen a desk window falls into when you've been away.

After a while with no typing or clicking in a window (10 minutes to start), the shell box fades
out and the window shows the desk's art, a big clock, your Claude accounts' usage and what each
tab is doing. Your Claudes keep running underneath. Any key or click brings you back, or, once
you've set one (`sakura-desk constellation`), only your secret star shape does (constellation.py).

    sakura-desk dormant now        go dormant in this window right away (to see it)
    sakura-desk dormant 15         go dormant after 15 minutes without input
    sakura-desk dormant off | on   stop / start going dormant on its own
    sakura-desk dormant            show the current setting

How it works: every 10 s the scene (sakura.py) calls check(SID), which looks in the background so
a slow tmux never stalls a frame. When the window has been idle long enough (and no popup you type
into is open), the box fades out and a borderless popup over the whole window runs this file with
--screen: it owns the window until a key or a click, then the box fades back in. (A popup, not
tmux's lock-client: a locked client counts as detached, and the desk's destroy-unattached then
destroys the window's scene session.) Idle is measured from the newest of the window's and the shell's
client_activity (typing inside the box popup never reaches the window's own), or the last wake.
It must never trap you: any error just ends the screen and the desk comes back.
Overrides, for tests: SAKURA_OUTER / SAKURA_INNER (tmux socket names), SAKURA_STATE (state dir),
SAKURA_DORMANT_CONF (settings file), SAKURA_DORMANT_NOSHOW=1 (don't reopen the box on wake).
"""
import datetime, json, math, os, random, re, select, shlex, signal, subprocess, sys, termios, time, tty, unicodedata

HERE = os.path.dirname(os.path.realpath(__file__))
OUTER = os.environ.get("SAKURA_OUTER", "sakura")
INNER = os.environ.get("SAKURA_INNER", "sakura-shell")
STATE = os.environ.get("SAKURA_STATE") or os.path.expanduser("~/.cache/sakura")
CONF = os.environ.get("SAKURA_DORMANT_CONF")      # tests only: a private json file instead of the settings
QUOTA = os.path.expanduser("~/.cache/sakura/quota.json")
DEFAULTS = {"enabled": True, "minutes": 10}
FADE_OUT = 0.7                              # the scene's box fade-out plays before the night screen

DIGITS = {                                  # 5 x 7 clock digits; ":" is one pixel wide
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
    ":": (" ", "#", "#", " ", "#", "#", " "),
}
INK, SHADOW, SOFT, DIMTXT = (255, 244, 248), (16, 12, 22), (226, 214, 232), (150, 136, 150)
PANEL, GOLD, GREEN, AMBER, RED, PINK = (14, 11, 20), (232, 192, 116), (155, 227, 165), (242, 211, 126), (255, 138, 138), (255, 157, 184)
BLACK = (0, 0, 0)


# ---- settings and state ------------------------------------------------------------------------
def _config():
    sys.path.insert(0, HERE)
    import config
    return config


def settings():
    if not CONF:                                                # your settings: [dormant] in settings.toml
        try:
            c = _config()
            return {"enabled": bool(c.get("dormant.enabled", True)), "minutes": c.get("dormant.minutes", 10)}
        except Exception:
            return dict(DEFAULTS)
    try:
        with open(CONF) as fh:
            d = json.load(fh)
        return {**DEFAULTS, **{k: d[k] for k in DEFAULTS if k in d}}
    except (OSError, ValueError, TypeError):
        return dict(DEFAULTS)


def save_settings(d):
    if not CONF:
        c = _config()
        c.set_value("dormant.enabled", d["enabled"])
        c.set_value("dormant.minutes", d["minutes"])
        return
    os.makedirs(os.path.dirname(CONF), exist_ok=True)
    tmp = CONF + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(d, fh)
    os.replace(tmp, CONF)


def state(sid, kind):
    return os.path.join(STATE, f"{sid}.{kind}")


def mtime(path):
    try:
        return os.stat(path).st_mtime
    except OSError:
        return 0.0


def tmux(sock, *args):
    try:
        return subprocess.run(["tmux", "-L", sock, *args], stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, timeout=2).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def active(sid):
    """Is this window's night screen up right now?"""
    try:
        with open(state(sid, "dormant")) as fh:
            os.kill(int(fh.read().strip() or 0), 0)
        return True
    except (OSError, ValueError):
        return False


def idle_seconds(sid, now=None):
    """Seconds since the last typing or clicking in this window (None: no window to measure)."""
    acts = [int(v) for v in (tmux(OUTER, "list-clients", "-t", sid, "-F", "#{client_activity}").split()) if v.isdigit()]
    if not acts:
        return None
    acts += [int(v) for v in tmux(INNER, "list-clients", "-t", sid, "-F", "#{client_activity}").split() if v.isdigit()]
    last = max(max(acts), mtime(state(sid, "woke")))
    return (time.time() if now is None else now) - last


def busy():
    """A popup you type into is open (the fisherman's log, the VPN screen, the accounts picker).
    Typing in a popup never shows up as tmux activity, so never sleep while one is up."""
    try:
        r = subprocess.run(["pgrep", "-f", r"sakura/tracker\.py|sakura/vpn\.py -S|clausona use|sakura/(devtools|projects|media)\.py -S"],
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=2)
        return bool(r.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        return True                                             # can't tell: stay awake


def due(sid):
    """Should this window go dormant now?"""
    s = settings()
    if not s["enabled"] or active(sid):
        return False
    idle = idle_seconds(sid)
    return idle is not None and idle >= max(1.0, float(s["minutes"])) * 60 and not busy()


def check(sid):
    """Called by the scene every 10 s: look in the background (tmux calls never stall a frame), and
    if this window has been left alone long enough, put it to sleep."""
    subprocess.Popen([sys.executable, os.path.realpath(__file__), "--check", sid], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def sleep(sid):
    """Fade the box out and cover the window with the night screen, in the background."""
    subprocess.Popen([sys.executable, os.path.realpath(__file__), "--sleep", sid], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _sleep_now(sid):
    """Fade the box out, then cover the whole window with the night screen, as a borderless popup.
    Not `lock-client`: tmux counts a locked client as detached, and the desk's destroy-unattached
    then destroys the window's scene session. A popup keeps the window attached, the scene running
    underneath. Blocks until you wake it; reopens at the new size if the window is resized."""
    client = (tmux(OUTER, "list-clients", "-t", sid, "-F", "#{client_name}").split() or [""])[0]
    if not client or active(sid):
        return
    os.makedirs(STATE, exist_ok=True)
    with open(state(sid, "dormant"), "w") as fh:                # asleep, for as long as this process lives
        fh.write(str(os.getpid()))
    try:
        box = (tmux(INNER, "list-clients", "-t", sid, "-F", "#{client_name}").split() or [""])[0]
        if box:                                                 # the box fades out first, like ctrl-]
            subprocess.run(["sh", os.path.join(HERE, "desk.sh"), "hide", sid, box], stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=5)
            time.sleep(FADE_OUT)
        me = os.path.realpath(__file__)
        env = " ".join(f"{k}={shlex.quote(v)}" for k, v in os.environ.items() if k.startswith("SAKURA_"))
        for _ in range(20):                                     # a resize closes it, to reopen at the new size
            size = tmux(OUTER, "display", "-p", "-c", client, "#{client_width} #{client_height}").split()
            if len(size) != 2 or not all(v.isdigit() for v in size):
                return
            w, h = size
            cmd = (f"env {env} {shlex.quote(sys.executable)} {shlex.quote(me)} --screen "
                   f"{shlex.quote(sid)} {shlex.quote(client)} {w} {h}")
            subprocess.run(["tmux", "-L", OUTER, "display-popup", "-c", client, "-E", "-B", "-x", "0", "-y", h,
                            "-w", w, "-h", h, cmd], stdin=subprocess.DEVNULL, capture_output=True)
            if not os.path.exists(state(sid, "resize")):
                return
            os.remove(state(sid, "resize"))
    finally:
        try:
            os.remove(state(sid, "dormant"))
        except OSError:
            pass


# ---- what the night screen shows ---------------------------------------------------------------
def usage_rows():
    """[(account, 5-hour %, weekly %, 5-hour reset 'h:mm pm')] for the Claude accounts."""
    try:
        sys.path.insert(0, HERE)
        import bar                                              # refreshes the cache when it's stale
        profiles = bar.profiles()
    except Exception:
        profiles = []
    rows = []
    for p in profiles:
        q = p.get("quota") or {}

        def pct(k):
            v = q.get(k)
            v = v.get("usedPercent") if isinstance(v, dict) else v
            return v if isinstance(v, (int, float)) and q.get("state", "ok") == "ok" else None

        reset = ""
        try:
            at = datetime.datetime.fromisoformat((q.get("session") or {}).get("resetsAt", "")).astimezone()
            reset = f"{at.hour % 12 or 12}:{at.minute:02d} {'am' if at.hour < 12 else 'pm'}"
        except (TypeError, ValueError, AttributeError):
            pass
        rows.append((p["name"].split(":", 1)[-1], pct("session"), pct("weekly"), reset))
    return rows


def tab_rows(now=None):
    """[(index, name, state, colour)] for every tab: working, needs you, or idle for how long."""
    now = time.time() if now is None else now
    rows = []
    for line in tmux(INNER, "list-windows", "-t", "sakura-home", "-F",
                     "#{window_index}\t#{window_name}\t#{window_activity}\t#{window_bell_flag}").splitlines():
        parts = line.split("\t")
        if len(parts) != 4 or not parts[2].isdigit():
            continue
        quiet = now - int(parts[2])
        if parts[3] == "1":
            st, col = "needs you", PINK
        elif quiet < 30:
            st, col = "working", GREEN
        else:
            m = int(quiet // 60)
            st, col = (f"idle {m // 60}h {m % 60}m" if m >= 60 else f"idle {max(1, m)}m"), DIMTXT
        rows.append((parts[0], parts[1], st, col))
    return rows


def meter(p):
    if p is None:
        return "  ?  ", DIMTXT
    n = min(5, round(p / 20))
    return "▓" * n + "░" * (5 - n), GREEN if p < 50 else AMBER if p < 80 else RED


# ---- drawing -----------------------------------------------------------------------------------
def mix(a, b, t):
    return (round(a[0] + (b[0] - a[0]) * t), round(a[1] + (b[1] - a[1]) * t), round(a[2] + (b[2] - a[2]) * t))


def wide(ch):
    return unicodedata.east_asian_width(ch) in ("W", "F")


def cell_px(c):
    ch, fg, bg = c
    return (bg, fg) if ch == "▄" else (fg, bg) if ch == "▀" else (bg, bg)


def px_cell(top, bot):
    return (" ", top, top) if top == bot else ("▄", bot, top)


class Night:
    """The night screen for a W x H window: the desk's art, dimmed, with the clock and the stats."""

    def __init__(self, W, H):
        self.W, self.H, self.scene, self.mode = W, H, None, None
        self.stats_at, self.usage, self.tabs = -1e9, [], []
        try:
            self.accounts = _config().addon("accounts")      # usage needs the accounts add-on
        except Exception:
            self.accounts = False
        self.stars = [(random.randrange(W), random.randrange(max(1, H * 2 // 3)), random.uniform(0, 6.3))
                      for _ in range(W * H // 40)]
        self.art()

    def art(self):
        """The desk's own scene, in the right light for the hour. Falls back to a starry sky."""
        h = time.localtime().tm_hour
        mode = "dawn" if 5 <= h < 8 else "day" if 8 <= h < 17 else "dusk" if 17 <= h < 20 else "night"
        if mode == self.mode and self.scene is not None:
            return
        self.mode = mode
        try:
            sys.path.insert(0, HERE)
            from scene import Scene
            sc = Scene(self.W, self.H, mode, desk=False)
            sc.show_hint, sc.greeting, sc.grow_start = False, ("", ""), -1e9   # full bloom, no greeting
            self.scene = sc
        except Exception:                                       # a scene that won't build: plain night sky
            self.scene = None

    def frame(self, now, dt):
        W, H = self.W, self.H
        f = None
        if self.scene is not None:
            try:
                f = self.scene.frame(now, dt)
            except Exception:
                self.scene = None
        if f is None:
            f = [[(" ", c, c)] * W for c in (mix((8, 10, 30), (24, 30, 70), y / max(1, H - 1)) for y in range(H))]
            for x, y, ph in self.stars:
                v = math.sin(now * 1.3 + ph)
                if v > 0.2 and y < H:
                    f[y][x] = ("." if v < 0.8 else "*", mix(f[y][x][2], (255, 250, 232), v), f[y][x][2])
        dim = 0.12 if self.mode == "night" else 0.3                # the room's lights are down
        f = [[(c[0], mix(c[1], BLACK, dim), mix(c[2], BLACK, dim)) for c in row] for row in f]
        self.overlay(f, now)
        return f

    def put(self, f, x, y, text, fg, bg=None):
        for ch in text:
            if not (0 <= y < self.H) or x >= self.W:
                return x
            w = 2 if wide(ch) else 1
            if x >= 0 and x + w <= self.W:
                b = f[y][x][2] if bg is None else bg
                f[y][x] = (ch, fg, b)
                if w == 2:
                    f[y][x + 1] = ("", fg, b)
            x += w
        return x

    def clock(self, f, x0, y0, text, sx, sy):
        """Big pixel digits at cell (x0, y0): each font pixel is sx columns by sy half-rows, shadowed."""
        px = {}
        X = x0
        for ch in text:
            g = DIGITS.get(ch)
            if not g:
                continue
            for fy, row in enumerate(g):
                for fx, on in enumerate(row):
                    if on == "#":
                        for dx in range(sx):
                            for dy in range(sy):
                                px[(X + fx * sx + dx, 2 * y0 + fy * sy + dy)] = INK
            X += (len(g[0]) + 1) * sx
        shadow = {(x + 1, y + 1): None for x, y in px if (x + 1, y + 1) not in px}
        for layer in (shadow, px):
            for (x, y), c in layer.items():
                if 0 <= x < self.W and 0 <= y // 2 < self.H:
                    t, b = cell_px(f[y // 2][x])
                    col = mix(t if y % 2 == 0 else b, SHADOW, 0.6) if c is None else c
                    t, b = (col, b) if y % 2 == 0 else (t, col)
                    f[y // 2][x] = px_cell(t, b)
        return X

    def overlay(self, f, now):
        W, H = self.W, self.H
        if now - self.stats_at > 15:                            # usage and tabs, every 15 s
            self.stats_at, self.usage, self.tabs = now, usage_rows() if self.accounts else [], tab_rows()
        lt = time.localtime()
        big = W >= 110 and H >= 34
        sx, sy = (2, 2) if big else (1, 2) if W >= 70 else (1, 1)
        x0, y0 = 4 if W >= 70 else 2, 2 if H >= 24 else 1
        end = self.clock(f, x0, y0, f"{lt.tm_hour % 12 or 12}:{lt.tm_min:02d}", sx, sy)
        rows = (7 * sy + 1) // 2
        self.put(f, end + 1, y0 + rows - 1, "am" if lt.tm_hour < 12 else "pm", SOFT)
        day = f"{time.strftime('%A', lt).lower()}, {time.strftime('%B', lt).lower()} {lt.tm_mday}"
        y = y0 + rows + 1
        self.put(f, x0, y, day, SOFT)
        y += 2
        lines = [("claude", GOLD, [])] if self.accounts else []
        for name, s5, wk, reset in self.usage:
            m5, c5 = meter(s5)
            mw, cw = meter(wk)
            lines.append((None, None, [(f"{name[:10]:<10} ", SOFT), ("5h ", DIMTXT), (m5, c5),
                                       (f" {'?' if s5 is None else round(s5):>3}%   ", SOFT), ("week ", DIMTXT), (mw, cw),
                                       (f" {'?' if wk is None else round(wk):>3}%", SOFT),
                                       (f"   resets {reset}" if reset else "", DIMTXT)]))
        if self.accounts and not self.usage:
            lines.append((None, None, [("usage not loaded yet", DIMTXT)]))
        lines += ([("", None, [])] if self.accounts else []) + [("tabs", GOLD, [])]
        for idx, name, st, col in self.tabs[:max(0, H - y - 8)]:
            nm = name if len(name) <= 28 else name[:27] + "…"
            lines.append((None, None, [(f"{idx:>2} ", DIMTXT), (f"{nm:<29}", SOFT), ("● " if st == "working" else "  ", col), (st, col)]))
        if not self.tabs:
            lines.append((None, None, [("no tabs open", DIMTXT)]))
        width = min(W - x0 - 2, max([sum(len(t) for t, _ in segs) for _, _, segs in lines] + [20]) + 4)
        top, bottom = y - 1, min(H - 3, y + len(lines))
        for yy in range(max(0, top), max(0, bottom) + 1):       # a dark glass panel, the art faintly behind
            for xx in range(max(0, x0 - 2), min(W, x0 - 2 + width)):
                ch, fg, bg = f[yy][xx]
                f[yy][xx] = (ch, mix(fg, PANEL, 0.72), mix(bg, PANEL, 0.72))
        for i, (title, col, segs) in enumerate(lines):
            if y + i > bottom:
                break
            if title:
                self.put(f, x0, y + i, title, col)
            x = x0
            for text, c in segs:
                x = self.put(f, x, y + i, text, c)
        hint = getattr(self, "hint", None)                      # the constellation lock sets its own
        hint = "any key or click to come back" if hint is None else hint
        self.put(f, (W - len(hint)) // 2, H - 1, hint, mix(SOFT, BLACK, 0.35))


def sgr(fg, bg):
    return f"\x1b[38;2;{fg[0]};{fg[1]};{fg[2]};48;2;{bg[0]};{bg[1]};{bg[2]}m"


def render(frame, prev):
    """Only the cells that changed. A cell holding "" is the right half of a wide glyph in the cell
    before it: if it changed, that glyph is redrawn."""
    out, style = [], None
    for y, row in enumerate(frame):
        prow = prev[y] if prev else None
        if prow == row:
            continue
        lastx = -2
        for x, c in enumerate(row):
            if prow is not None and prow[x] == c:
                continue
            if c[0] == "":
                if lastx >= x - 1 or x == 0:
                    lastx = x
                    continue
                x, c = x - 1, row[x - 1]
            if x != lastx + 1:
                out.append(f"\x1b[{y + 1};{x + 1}H")
            if (c[1], c[2]) != style:
                style = (c[1], c[2])
                out.append(sgr(c[1], c[2]))
            out.append(c[0])
            lastx = x
    if out:
        out.append("\x1b[0m")
    return "".join(out)


def screen(sid, client, w, h):
    """The night screen, in a borderless popup over the whole window: it owns the window until a
    key or a click, then the box fades back in. If the window is resized it closes itself and the
    sleeper (_sleep_now) reopens it at the new size."""
    if not (os.isatty(0) and os.isatty(1)):
        return
    os.environ.setdefault("COLORTERM", "truecolor")
    os.makedirs(STATE, exist_ok=True)
    fd, out = 0, sys.stdout
    old = termios.tcgetattr(fd)
    signal.signal(signal.SIGINT, signal.SIG_IGN)                # ctrl-c just wakes it, like any key
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    signal.signal(signal.SIGHUP, lambda *_: sys.exit(0))
    resized, sized_at = False, time.monotonic()
    lock, slept_at = None, time.time()
    try:
        W, H = os.get_terminal_size()
        try:                                                    # the constellation lock, if a shape is set
            sys.path.insert(0, HERE)
            import constellation
            stored = constellation.load()
            lock = constellation.Lock(W, H, stored) if stored and W >= 30 and H >= 14 else None
        except Exception:
            lock = None
        tty.setraw(fd)
        out.write("\x1b[?1049h\x1b[?25l\x1b[?1000h\x1b[?1002h\x1b[?1006h\x1b[0m\x1b[2J")
        night, prev, last = Night(W, H), None, time.monotonic()
        while True:
            now = time.monotonic()
            dt, last = min(0.25, now - last), now
            if lock is not None:
                lock.tick(now)
                if lock.done(now) or constellation.unlocked_since(slept_at):
                    return                                      # the right shape, or `sakura-desk unlock`
                night.hint = lock.hint(now)
            if now - sized_at > 2:                              # window resized: close, to reopen to fit
                sized_at = now
                size = tmux(OUTER, "display", "-p", "-c", client, "#{client_width} #{client_height}").split()
                if len(size) == 2 and size != [str(w), str(h)]:
                    resized = True
                    return
            if night.W >= 20 and night.H >= 8:
                night.art()                                     # the light changes with the hour
                f = night.frame(now, dt)
                if lock is not None:
                    lock.draw(f, now)
                out.write(render(f, prev))
                out.flush()
                prev = f
            fps = 1 / 30 if lock is not None and lock.revealed(now) else 1 / 8   # smooth while you trace
            if select.select([fd], [], [], max(0.0, fps - (time.monotonic() - now)))[0]:
                data = os.read(fd, 1024)
                if data and lock is None:                       # any key or click: wake up
                    return
                if data:
                    lock.feed(data, time.monotonic())
    finally:
        try:
            out.write("\x1b[?1000l\x1b[?1002l\x1b[?1006l\x1b[0m\x1b[2J\x1b[?25h\x1b[?1049l")
            out.flush()
            termios.tcsetattr(fd, termios.TCSANOW, old)
        except (OSError, termios.error):
            pass
        if resized:
            open(state(sid, "resize"), "w").close()             # the sleeper reopens us at the new size
        else:
            open(state(sid, "woke"), "w").close()               # waking counts as activity
            if not os.environ.get("SAKURA_DORMANT_NOSHOW"):     # the box fades back in once the popup closes
                subprocess.Popen(["sh", "-c", f"sleep 0.1; sh '{os.path.join(HERE, 'desk.sh')}' show '{sid}'"],
                                 start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)


def cli(args):
    s = settings()
    if not args:
        print(f"dormant: {'on' if s['enabled'] else 'off'}, after {s['minutes']} min without input "
              "(sakura-desk dormant now | on | off | MINUTES)")
        return 0
    a = args[0]
    if a == "now":
        # this window = the shell client you just typed into (the newest activity)
        clients = []
        for line in tmux(INNER, "list-clients", "-F", "#{client_activity}\t#{session_name}").splitlines():
            act, _, sess = line.partition("\t")
            if act.isdigit() and sess.startswith("sakura-") and sess != "sakura-home":
                clients.append((int(act), sess))
        sid = os.environ.get("SAKURA_DORMANT_SID") or (max(clients)[1] if clients else "")
        ok = sid and subprocess.run(["tmux", "-L", OUTER, "has-session", "-t", sid], stdin=subprocess.DEVNULL,
                                    capture_output=True).returncode == 0
        if not ok:
            print("run this from a tab inside a sakura desk window")
            return 1
        sleep(sid)
        return 0
    if a in ("on", "off"):
        s["enabled"] = a == "on"
    elif re.fullmatch(r"\d+(\.\d+)?", a) and float(a) >= 1:
        s["minutes"], s["enabled"] = (int(float(a)) if float(a).is_integer() else float(a)), True
    else:
        print("usage: sakura-desk dormant [now | on | off | MINUTES]", file=sys.stderr)
        return 2
    save_settings(s)
    print(f"dormant: {'on' if s['enabled'] else 'off'}, after {s['minutes']} min without input")
    return 0


if __name__ == "__main__":
    argv = sys.argv[1:]
    try:
        if argv[:1] == ["--screen"] and len(argv) == 5:
            screen(argv[1], argv[2], int(argv[3]), int(argv[4]))
        elif argv[:1] == ["--sleep"] and len(argv) > 1:
            _sleep_now(argv[1])
        elif argv[:1] == ["--check"] and len(argv) > 1:
            if due(argv[1]):
                _sleep_now(argv[1])
        else:
            sys.exit(cli(argv))
    except SystemExit:
        raise
    except Exception:                                           # never trap you behind the night screen
        pass
