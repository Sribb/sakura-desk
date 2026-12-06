#!/usr/bin/env python3
"""sakura: an animated, interactive cherry-blossom bonsai under Mt. Fuji,
painted across your whole terminal window.

    space       petal gust             click       scatter petals
    scroll      blow the wind          up arrow    grow a new tree
    left/right  change time of day     enter/esc   close the scene

Any other key closes the scene and is handed straight to your shell,
so you can just start typing. The finished scene stays above your prompt.

    sakura --desk           run as the live backdrop behind a floating shell (see desk.sh)
    sakura --box COLS ROWS  print where desk mode's shell box goes: x y w h
"""
import fcntl, os, pwd, re, select, signal, subprocess, sys, termios, time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from art import MODES, sgr  # noqa: E402
from scene import Scene, desk_box, shell_size, terminal_mode  # noqa: E402
try:
    import config  # noqa: E402  (your settings: ~/.config/sakura/settings.toml)
except Exception:                                                   # never let a bad settings module stop the desk
    config = None
try:
    import dormant  # noqa: E402  (the night screen a window sleeps into when left alone)
except Exception:                                                   # it must never take the scene down
    dormant = None

MOUSE_SGR = re.compile(rb"\x1b\[<(\d+);(\d+);(\d+)([Mm])")
MOUSE_TAIL = re.compile(rb"\[?<?\d{0,4};?\d{1,4};\d{1,4}[Mm]")    # a mouse report that lost its start


def unfinished(data):
    """Where an escape sequence cut off at the end of data begins (to keep for the next read), or None.
    A fast scroll can split a mouse report across reads; its tail must not be taken for typing
    (it was: "76;54M" got typed into the shell and popped the box open)."""
    i = data.rfind(b"\x1b", max(0, len(data) - 32))
    if i < 0:
        return None
    tail = data[i:]
    if len(tail) == 1 or tail == b"\x1bO" or (tail.startswith(b"\x1b[M") and len(tail) < 6):
        return i
    if tail[1:2] != b"[" or tail.startswith(b"\x1b[M"):
        return None
    return None if any(0x40 <= c <= 0x7E for c in tail[2:]) else i


def show_shell(typed=b""):
    """Desk mode: bring the floating shell back (same as pressing ctrl-]). Anything typed or
    dropped onto the scene meanwhile (e.g. a file dragged in from Finder) is passed to the shell."""
    sid = os.environ.get("SAKURA_ID")
    if not sid:
        return
    quiet = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    text = "".join(ch for ch in typed.decode("utf-8", "replace") if ch >= " " or ch == "\t")
    if text:
        subprocess.run(["tmux", "-L", "sakura-shell", "send-keys", "-t", sid, "-l", text], **quiet)
    subprocess.Popen(["sh", os.path.join(HERE, "desk.sh"), "show", sid], start_new_session=True, **quiet)


def open_log(scene, desk):
    """Clicked the fisherman: his log opens. In desk mode, in a popup over the scene (the scene keeps
    running underneath); otherwise the scene steps aside for it (see main)."""
    if desk and os.environ.get("TMUX"):
        cmd = f"python3 '{os.path.join(HERE, 'tracker.py')}'"
        subprocess.Popen(["tmux", "display-popup", "-E", "-w", str(min(80, scene.W - 2)), "-h", str(min(26, scene.H - 2)),
                          "-b", "rounded", "-S", "fg=#e8c074", "-T", " the fisherman's log · drag this edge to move ", cmd],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    else:
        scene.want_log = True


def render(frame, prev):
    """Only send the cells that changed since the last frame. A cell holding "" is the right half
    of a wide glyph (like 桜) in the cell before it: if it changed, that glyph is redrawn."""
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
                if lastx >= x - 1 or x == 0:                        # its glyph was just drawn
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


def box_attached(sid):
    """Desk mode: is this window's shell box up (an inner tmux client attached)? Its size (cols, rows)
    if so, False if not, None = can't tell."""
    try:
        r = subprocess.run(["tmux", "-L", "sakura-shell", "list-clients", "-t", sid, "-F",
                            "#{client_width} #{client_height}"],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=1)
        sizes = [tuple(int(v) for v in line.split()) for line in r.stdout.splitlines() if line.strip()]
        return sizes[0] if sizes else False
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def fx_mtime(path):
    try:
        return os.stat(path).st_mtime_ns if path else 0
    except OSError:
        return 0


def greeting():
    try:
        name = (config.name() if config else pwd.getpwuid(os.getuid()).pw_gecos).split()
        name = name[0].lower() if name else ""
    except (KeyError, IndexError):
        name = ""
    lt = time.localtime()
    h = lt.tm_hour
    hello = ("good morning" if 5 <= h < 12 else "good afternoon" if 12 <= h < 17
             else "good evening" if 17 <= h < 21 else "good night") + (f", {name}" if name else "")
    return hello, f"{time.strftime('%a %b', lt)} {lt.tm_mday} · {h % 12 or 12}:{lt.tm_min:02d} {'am' if h < 12 else 'pm'}"


def handle_input(data, scene, now, desk=False):
    """Returns None to keep running, or the bytes to hand to the shell on exit.
    In desk mode the scene never exits: Enter or typing brings the shell box back instead."""
    i = 0
    while i < len(data):
        if data[i] == 0x1B:
            m = MOUSE_SGR.match(data, i)
            if m or (data[i:i + 3] == b"\x1b[M" and len(data) >= i + 6):
                if m:
                    b, x, y, press = int(m[1]), int(m[2]), int(m[3]), m[4] == b"M"
                    i = m.end()
                else:
                    b, x, y, press = data[i + 3] - 32, data[i + 4] - 32, data[i + 5] - 32, True
                    i += 6
                if b & 64:
                    scene.gust(now, 2.5 if b & 1 else -2.5, 4)
                elif press and not b & 32 and (b & 3) != 3:
                    if scene.fisherman_at(x - 1, y - 1, now) and (not config or config.addon("fisherman")):
                        open_log(scene, desk)
                    else:
                        scene.burst(now, x - 1, y - 1)
                continue
            seq = data[i + 1:i + 3]
            if seq in (b"[A", b"OA"):
                scene.new_tree()
            elif seq in (b"[C", b"OC", b"[D", b"OD"):
                step = 1 if seq[1:] == b"C" else -1
                scene.mode = MODES[(MODES.index(scene.mode) + step) % len(MODES)]
                scene.build_base()
            elif i + 1 == len(data) or seq[:1] not in (b"[", b"O"):
                if desk:
                    return None
                return b""                                         # bare Esc / Alt-key: just close
            j = i + 2
            while j < len(data) and not 0x40 <= data[j] <= 0x7E:
                j += 1
            i = j + 1
            continue
        b = data[i]
        if b == 0x20:
            scene.gust(now)
            i += 1
            continue
        m = MOUSE_TAIL.match(data, i)
        if m:                                                       # the tail of a mouse report: never typing
            i = m.end()
            continue
        if desk:
            if b in (0x0D, 0x0A) or b >= 0x21:
                show_shell(b"" if b in (0x0D, 0x0A) else data[i:])
                return None
            i += 1
            continue
        if b in (0x0D, 0x0A) or (b < 0x20 and b != 0x09) or b == 0x7F:
            return b""
        return data[i:]
    return None


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--box":
        print(*desk_box(int(sys.argv[2]), int(sys.argv[3])))
        return
    desk = "--desk" in sys.argv[1:]
    if not (os.isatty(0) and os.isatty(1)):
        return
    cols, rows = os.get_terminal_size()
    if cols < 44 or rows < 14:
        return
    h = time.localtime().tm_hour
    mode = "dawn" if 5 <= h < 8 else "day" if 8 <= h < 17 else "dusk" if 17 <= h < 20 else "night"
    fixed = config.get("desk.time_of_day") if config else "auto"   # a fixed light from your settings
    mode = fixed if fixed in MODES else mode
    desk_fps = config.get("desk.fps", 12) if config else 12
    fd, out = 0, sys.stdout
    old = termios.tcgetattr(fd)
    new = termios.tcgetattr(fd)
    new[3] &= ~(termios.ECHO | termios.ICANON)
    new[6][termios.VMIN], new[6][termios.VTIME] = 1, 0
    flags = {"resize": 0.0}                                         # when the window last changed size
    signal.signal(signal.SIGWINCH, lambda *_: flags.__setitem__("resize", time.monotonic()))
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    signal.signal(signal.SIGHUP, lambda *_: sys.exit(0))
    signal.signal(signal.SIGTSTP, signal.SIG_IGN)
    if desk:
        signal.signal(signal.SIGINT, signal.SIG_IGN)                # the backdrop shouldn't die to ctrl-c
    passthrough, scene, prev = b"", None, None
    try:
        termios.tcsetattr(fd, termios.TCSANOW, new)
        out.write("\x1b[?25l\x1b[?1000h\x1b[?1006h\x1b[0m\x1b[2J")
        scene = Scene(cols, rows, mode, desk=desk)
        scene.greeting = greeting()
        last, minute = time.monotonic(), time.localtime().tm_min
        # desk mode: desk.sh writes "open"/"close" here so the scene can fade the shell box in/out
        sid = os.environ.get("SAKURA_ID", "") if desk else ""
        fx_path = os.path.expanduser(f"~/.cache/sakura/{sid}.fx") if desk else ""
        fx_seen = fx_mtime(fx_path)
        # the scene paints the box's frame, so it must know whether the box is up: ask tmux at
        # start (the scene may have restarted under an open box) and now and then after that,
        # in case the box went away without a "close" (e.g. the hide helper's backstop)
        # (two misses in a row before dropping the frame: a refit briefly closes the box)
        scene.box_open, checked = bool(sid) and bool(box_attached(sid)), time.monotonic()
        small, misses, relaid, carry, carried = False, 0, 0.0, b"", 0.0
        wrong_before, refitted = False, set()                       # wrong-sized box self-heal (below)
        dormant_at, dormant_on = time.monotonic(), False            # dormant mode (below)
        while True:
            now = time.monotonic()
            dt, last = min(0.1, now - last), now
            if sid and now - checked > 2.5 and not scene.fx and now - scene.fx_at > 2.5:
                checked, up = now, box_attached(sid)
                misses = 0 if up else misses + (up is False)
                if up or misses >= 2:
                    scene.box_open = bool(up)
                # a box the wrong size for the window (a resize no refit caught leaves dead rows in
                # it) gets re-fitted: once per window size, and only when two checks in a row see it,
                # so a refit already in flight finishes first
                wrong = (bool(up) and not small and not flags["resize"]
                         and up != shell_size(scene.W, scene.H) and (scene.W, scene.H))
                if wrong and wrong == wrong_before and wrong not in refitted:
                    refitted.add(wrong)
                    subprocess.Popen(["sh", os.path.join(HERE, "desk.sh"), "fit", sid], start_new_session=True,
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                wrong_before = wrong
                # dormant mode: a window left alone long enough sleeps into the night screen. check()
                # does its tmux calls in the background, so a slow tmux never stalls a frame (dormant.py)
                if dormant:
                    try:
                        dormant_on = dormant.active(sid)            # asleep: nobody sees us, go slow
                        if not dormant_on and now - dormant_at > 10 and not flags["resize"]:
                            dormant_at = now
                            dormant.check(sid)
                    except Exception:
                        dormant_on = False
            stamp = fx_mtime(fx_path)
            if stamp != fx_seen:
                fx_seen = stamp
                try:
                    with open(fx_path) as fh:
                        scene.start_fx(fh.read().strip(), now)
                except OSError:
                    pass
            if flags["resize"]:
                # Follow a resize (dragging an edge, zooming) live, but re-lay the scene out at
                # most ~8 times a second, and once more when it settles. In between, paint nothing:
                # until it's re-laid out, our frame is the wrong size for the window.
                settled = now - flags["resize"] >= 0.2
                if not settled and now - relaid < 0.12:
                    time.sleep(0.02)
                    continue
                if settled:
                    flags["resize"] = 0.0
                relaid = now
                cols, rows = os.get_terminal_size()
                small, prev = cols < 44 or rows < 14, None          # prev None: repaint every cell (no clear, no flash)
                if small and not desk and settled:
                    break
                if small:
                    out.write("\x1b[0m\x1b[2J")
                    out.flush()
                elif (cols, rows) != (scene.W, scene.H):
                    scene.resize(cols, rows)
            if small:                                               # desk: too small to paint, wait it out
                time.sleep(0.1)
                continue
            if scene.want_log:                                      # plain mode: the log takes the screen
                scene.want_log = False
                out.write("\x1b[?1000l\x1b[?1006l\x1b[0m\x1b[2J\x1b[?25h")
                out.flush()
                termios.tcsetattr(fd, termios.TCSANOW, old)
                subprocess.run(["python3", os.path.join(HERE, "tracker.py")])
                termios.tcsetattr(fd, termios.TCSANOW, new)
                out.write("\x1b[?25l\x1b[?1000h\x1b[?1006h\x1b[0m\x1b[2J")
                prev = None
            if time.localtime().tm_min != minute:
                minute = time.localtime().tm_min
                scene.greeting = greeting()
            frame = scene.frame(now, dt)
            out.write(render(frame, prev))
            out.flush()
            prev = frame
            covered = desk and scene.box_open and not scene.fx and terminal_mode()  # terminal-only: nobody sees it
            fps = 30 if scene.fx else 2 if dormant_on or covered else min(9, desk_fps) if desk and scene.box_open else desk_fps if desk else 20 if scene.W * scene.H <= 5000 else 15  # desk: go easy
            wait = max(0.0, 1 / fps - (time.monotonic() - now))
            ready, _, _ = select.select([fd], [], [], min(wait, 0.05) if carry else wait)
            data = b""
            if ready:
                data, carry = carry + os.read(fd, 4096), b""
                cut = unfinished(data)
                if cut is not None:                                 # finish it on the next read
                    data, carry, carried = data[:cut], data[cut:], time.monotonic()
            elif carry and time.monotonic() - carried > 0.05:       # nothing followed: a lone Esc after all
                data, carry = carry, b""
            if data:
                result = handle_input(data, scene, time.monotonic(), desk)
                if result is not None:
                    passthrough = result
                    break
    except KeyboardInterrupt:
        pass
    finally:
        try:
            # hand typed keys to the shell while echo is still off, so they aren't printed twice
            for b in passthrough:
                fcntl.ioctl(fd, termios.TIOCSTI, bytes([b]))
        except OSError:
            pass
        try:
            out.write("\x1b[?1000l\x1b[?1006l\x1b[0m")
            if scene is not None and prev is not None and not desk:
                scene.show_hint = False                           # keep the painting, drop the key guide
                scene.grow_start = -1e9                            # and always leave the tree in full bloom
                out.write(render(scene.frame(time.monotonic(), 0.0), prev))
                out.write(f"\x1b[0m\x1b[{scene.H};1H\n")           # scroll once: prompt sits under the scene
            out.write("\x1b[?25h")
            out.flush()
            termios.tcsetattr(fd, termios.TCSANOW, old)
        except (OSError, termios.error):
            pass


if __name__ == "__main__":
    main()
