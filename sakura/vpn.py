#!/usr/bin/env python3
"""sakura vpn: a one-key Proton VPN switch for the desk (the [ vpn ] button on the bar opens it).

    vpn.py [-S SOCKET]      the popup: enter connects / disconnects, q closes
    vpn.py on | off         connect / disconnect without the popup (waits, prints the result)
    vpn.py status           connected | connecting | disconnecting | disconnected | missing
    vpn.py badge            the bar button's label (tmux format, called by the status line)

How it connects: Proton only lets traffic through a tunnel that its own app started (a tunnel
started with `scutil --nc start` stays locked to Proton's API, so nothing loads). So "on" opens
the Proton app in the background, Proton's own Auto-connect (Fastest) connects, and the window is
hidden again. "off" quits the app, which drops the tunnel (`scutil --nc stop` alone doesn't stick:
the app reconnects right away). Needs the Proton VPN app, logged in, with Auto-connect turned on.
"""
import math, os, re, select, shutil, subprocess, sys, termios, threading, time, tty

SERVICE = APP = "ProtonVPN"          # the macOS VPN service name and the app's process name
APP_PATH = "/Applications/ProtonVPN.app"
LOG = os.path.expanduser("~/Library/Containers/ch.protonvpn.mac/Data/Library/Logs/ProtonVPN.log")
TMUX = shutil.which("tmux") or "/opt/homebrew/bin/tmux"
CONNECT_TIMEOUT = 45
GREEN, GOLD, RED, DIM, PINK, TEXT = "#9be3a5", "#f2d37e", "#ff8a8a", "#8f7f88", "#f4b6cc", "#cdb8c2"
STATES = ("connected", "connecting", "reasserting", "disconnecting", "disconnected")


def run(*cmd, timeout=10):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return subprocess.CompletedProcess(cmd, 1, "", "")


def status():
    first = (run("scutil", "--nc", "status", SERVICE, timeout=3).stdout.splitlines() or [""])[0].strip().lower()
    if first == "reasserting":                                      # macOS re-establishing after a network change
        return "connecting"
    return first if first in STATES else "missing"


def app_running():
    return run("pgrep", "-x", APP).returncode == 0


def auto_connect_on():
    return run("defaults", "read", "ch.protonvpn.mac", "AutoConnect").stdout.strip() == "1"


def hide_app():
    """Tuck Proton's window away (cosmetic: if macOS says no, the window just stays behind the Terminal)."""
    run("osascript", "-e", f'tell application "System Events" to set visible of process "{APP}" to false')


def app_visible():
    return run("osascript", "-e", f'tell application "System Events" to get visible of process "{APP}"',
               timeout=5).stdout.strip() == "true"


def wait_quit(wait):
    end = time.time() + wait
    while time.time() < end and app_running():
        time.sleep(0.2)
    return not app_running()


# Proton's "VPN Connection Active: Cancel / Continue?" quit dialog only shows up for macOS
# accessibility while Proton is frontmost, so: bring it forward, press Continue, and hand focus
# back to whatever app had it (a half-second flash).
CONFIRM_QUIT = """
tell application "System Events"
  set prev to name of first process whose frontmost is true
  set done to false
  tell process "%s"
    set frontmost to true
    repeat 30 times
      repeat with w in windows
        try
          if subrole of w is "AXDialog" and (exists button "Continue" of w) then
            click button "Continue" of w
            set done to true
            exit repeat
          end if
        end try
      end repeat
      if done then exit repeat
      delay 0.1
    end repeat
  end tell
  if prev is not "%s" then
    try
      set frontmost of process prev to true
    end try
  end if
end tell
""" % (APP, APP)


def quit_app(wait=8.0):
    """Quit Proton, which drops its tunnel. While connected, Proton first asks whether to
    disconnect (invisibly, since it's hidden): answer it with Continue."""
    run("osascript", "-e", f'ignoring application responses\nquit app "{APP}"\nend ignoring')
    if wait_quit(1.5):
        return True
    run("osascript", "-e", CONFIRM_QUIT)
    return wait_quit(wait)


def start_connect():
    """Kick off a connection. Returns '' when it's on its way, or what's stopping it."""
    if not os.path.isdir(APP_PATH):
        return "Proton VPN app not found in /Applications"
    if status() == "missing":
        return "Proton isn't set up yet: open the app and sign in"
    if not auto_connect_on():
        return "turn on Auto-connect in Proton's settings first"
    if status() in ("connected", "connecting"):
        return ""
    if app_running() and not quit_app():                            # Auto-connect only fires when the app starts
        return "Proton didn't quit: check its window"
    if status() != "disconnected":                                  # a stray tunnel the app didn't start
        run("scutil", "--nc", "stop", SERVICE)
    # -g: open in the background. Not -j (fully hidden): then Proton skips its login and never auto-connects.
    if run("open", "-g", "-a", APP).returncode != 0:
        return "couldn't open the Proton app"
    return ""


def disconnect():
    """Drop the tunnel. Returns '' when off, or what went wrong."""
    if app_running() and not quit_app():
        return "Proton didn't quit: check its window"
    if status() not in ("disconnected", "missing"):                 # a tunnel left behind without the app
        run("scutil", "--nc", "stop", SERVICE)
    end = time.time() + 6
    while time.time() < end and status() not in ("disconnected", "missing"):
        time.sleep(0.3)
    return "" if status() in ("disconnected", "missing") else "still disconnecting: try again in a moment"


def log_tail(pattern):
    """The last match of pattern in Proton's logs: the current one first, then the rotated ones."""
    folder = os.path.dirname(LOG)
    try:
        rotated = sorted((f for f in os.listdir(folder) if f.startswith("ProtonVPN.") and f != "ProtonVPN.log"),
                         reverse=True)
    except OSError:
        return ""
    for name in ["ProtonVPN.log"] + rotated[:3]:
        try:
            with open(os.path.join(folder, name), "rb") as fh:
                fh.seek(0, 2)
                fh.seek(max(0, fh.tell() - 262144))
                found = re.findall(pattern, fh.read().decode("utf-8", "replace"))
        except OSError:
            continue
        if found:
            return found[-1]
    return ""


def server():
    """Name of the server Proton picked last (e.g. US-FREE#128), best effort from its logs."""
    return log_tail(r"Server selected: (\S+)")


def details():
    """What the connection screen shows: server, protocol, server IP, and when it connected."""
    out = {"server": server(), "protocol": "", "ip": "", "since": None}
    m = log_tail(r"protocol for (\d+\.\d+\.\d+\.\d+) is (\w+)")
    if m:
        out["ip"], proto = m
        out["protocol"] = {"wireGuard": "WireGuard", "openVpn": "OpenVPN", "ike": "IKEv2"}.get(proto, proto)
    when = re.search(r"LastStatusChangeTime : (\S+ \S+)", run("scutil", "--nc", "status", SERVICE, timeout=3).stdout)
    if when:
        try:
            out["since"] = time.mktime(time.strptime(when[1], "%m/%d/%Y %H:%M:%S"))
        except ValueError:
            pass
    return out


def badge():
    """The whole bar button, coloured by state: green when on, gold while switching, grey when off."""
    s = status()
    if s == "connected":
        return f"#[fg={GREEN}][ ● vpn ]"
    if s in ("connecting", "disconnecting"):
        return f"#[fg={GOLD}][ ◌ vpn ]"
    return f"#[fg={DIM}][ ○ vpn ]"


def refresh_bar(sock):
    """Redraw the bar on every desk window now instead of at the next 10 s tick."""
    if not sock:
        return
    for client in run(TMUX, "-S", sock, "list-clients", "-F", "#{client_name}").stdout.split():
        run(TMUX, "-S", sock, "refresh-client", "-S", "-t", client)


def wait_connected(on_tick=None):
    """After start_connect(): wait for the tunnel, hiding Proton's window when it pops up."""
    end = time.time() + CONNECT_TIMEOUT
    while time.time() < end:
        s = status()
        if app_running() and app_visible():
            hide_app()
        if s == "connected":
            time.sleep(0.6)                                         # the window can appear just after connecting
            if app_visible():
                hide_app()
            return ""
        if on_tick:
            on_tick()
        time.sleep(0.4)
    return "couldn't connect: open Proton to see why"


# ---------------- the connection screen ----------------
# A dark Proton-style screen: a spinning pixel globe whose atmosphere glows green (protected), red
# (unprotected) or gold (connecting); a status pill, the connection's details, and a big button.
# Pixels are drawn two per cell with ▄ (bottom colour as fg, top as bg): ▀ draws short in SF Mono.

RESET, SPIN = "\x1b[0m", "◜◠◝◞◡◟"
BG, INK, MUTED, LINE = (22, 20, 34), (236, 232, 245), (130, 124, 152), (52, 48, 74)
OK, BAD, WAIT, OCEAN = (52, 206, 146), (238, 92, 96), (242, 198, 96), (26, 28, 70)
LAND = {"connected": (104, 228, 176), "connecting": (236, 206, 128), "disconnecting": (236, 206, 128),
        "disconnected": (152, 142, 196), "missing": (152, 142, 196)}
WORLD = [  # land per 10 deg of longitude (from -180), one row per 10 deg of latitude (from 90 N)
    [(14, 15)], [(6, 10), (12, 15), (19, 19), (23, 23), (27, 28)], [(1, 11), (13, 14), (16, 16), (19, 35)],
    [(5, 11), (17, 31), (33, 34)], [(5, 11), (17, 32)], [(6, 10), (17, 31)], [(7, 10), (16, 23), (25, 30)],
    [(8, 9), (16, 22), (25, 26), (28, 29)], [(10, 12), (17, 22), (28, 30)], [(10, 14), (19, 22), (28, 32)],
    [(10, 14), (19, 22), (30, 32)], [(11, 13), (19, 20), (29, 32)], [(11, 12), (20, 20), (31, 32), (35, 35)],
    [(10, 11), (35, 35)], [(11, 11)], [(12, 12), (24, 34)], [(4, 12), (15, 35)], [(0, 35)]]
WORLD = [{i for a, b in row for i in range(a, b + 1)} for row in WORLD]
PLACES = {"US": ("United States", 38, -97), "NL": ("Netherlands", 52, 5), "JP": ("Japan", 36, 138),
          "PL": ("Poland", 52, 19), "RO": ("Romania", 45, 25), "NO": ("Norway", 61, 8), "CA": ("Canada", 56, -106),
          "MX": ("Mexico", 23, -102), "CH": ("Switzerland", 47, 8), "DE": ("Germany", 51, 10),
          "UK": ("United Kingdom", 54, -2), "FR": ("France", 46, 2), "SE": ("Sweden", 60, 18),
          "SG": ("Singapore", 1, 104), "IS": ("Iceland", 65, -18), "AU": ("Australia", -25, 134)}


def mix(a, b, t):
    t = 0.0 if t < 0 else 1.0 if t > 1 else t
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def land(lat, lon):
    return int((lon + 180) // 10) % 36 in WORLD[min(17, max(0, int((90 - lat) // 10)))]


def globe(R, rot, state, pin, t):
    """Pixels {(x, y): colour} of a lit, spinning globe of radius R (pixels are square: 1 column
    wide, half a row tall), centred on (0, 0), with its atmosphere and an optional pin."""
    px, glow = {}, OK if state == "connected" else WAIT if state in ("connecting", "disconnecting") else BAD
    ground = LAND.get(state, LAND["disconnected"])
    span = int(R + 3)
    for y in range(-span, span + 1):
        for x in range(-span, span + 1):
            d = math.hypot(x, y) / R
            if d > 1:                                               # the atmosphere, fading out
                if d < 1.32:
                    px[(x, y)] = mix(BG, glow, (1 - (d - 1) / 0.32) ** 2 * (0.7 + 0.15 * math.sin(t * 3)))
                continue
            nx, ny = x / R, y / R
            nz = math.sqrt(max(0.0, 1 - nx * nx - ny * ny))
            lat, lon = math.degrees(math.asin(-ny)), (math.degrees(math.atan2(nx, nz)) + rot + 180) % 360 - 180
            lit = 0.3 + 0.7 * max(0.0, -0.45 * nx - 0.55 * ny + 0.7 * nz)
            if land(lat, lon):
                c = mix(mix(ground, (20, 20, 40), 0.55), ground, lit)
            else:
                grid = abs(lat) % 30 < 2.2 or abs(lon) % 30 < 2.6
                c = mix(OCEAN, (64, 70, 140) if grid else (48, 56, 128), lit)
            px[(x, y)] = mix(c, glow, max(0.0, d - 0.82) * 1.6)     # the rim catches the glow
    if pin:                                                          # where the tunnel comes out
        lat, lon = math.radians(pin[0]), math.radians(pin[1] - rot)
        if math.cos(lat) * math.cos(lon) > 0.15:
            x, y = round(R * math.cos(lat) * math.sin(lon)), round(-R * math.sin(lat))
            ring = 1 + (t * 2) % 2
            for a in range(0, 360, 30):
                p = (round(x + ring * math.cos(math.radians(a))), round(y + ring * math.sin(math.radians(a)) ))
                if p in px:
                    px[p] = mix(px[p], (255, 255, 255), 0.5 * (1 - ring / 3))
            px[(x, y)], px[(x, y - 1)] = (255, 255, 255), (255, 250, 220)
    return px


class Screen:
    def __init__(self):
        self.cells, self.buttons = {}, {}

    def text(self, x, y, s, fg=INK, bg=BG, bold=False):
        for i, ch in enumerate(s):
            self.cells[(x + i, y)] = (ch, fg, bg, bold)

    def pixels(self, px, ox, oy):
        """Composite pixels (x, y half-rows) at cell origin (ox, oy): two per cell, as ▄."""
        cols = {}
        for (x, y), c in px.items():
            cols.setdefault((ox + x, oy * 2 + y), c)
        for (x, Y), c in cols.items():
            if Y % 2 == 0:
                bot = cols.get((x, Y + 1), BG)
                self.cells[(x, Y // 2)] = ("▄", bot, c, False) if bot != c else (" ", c, c, False)
            elif (x, Y - 1) not in cols:
                self.cells[(x, Y // 2)] = ("▄", c, BG, False)

    def flush(self, W, H):
        out, style = ["\x1b[H"], None
        for y in range(H):
            out.append(f"\x1b[{y + 1};1H")
            for x in range(W):
                ch, fg, bg, bold = self.cells.get((x, y), (" ", INK, BG, False))
                if (fg, bg, bold) != style:
                    style = (fg, bg, bold)
                    out.append(f"\x1b[{'1' if bold else '0'};38;2;{fg[0]};{fg[1]};{fg[2]};48;2;{bg[0]};{bg[1]};{bg[2]}m")
                out.append(ch)
        sys.stdout.write("".join(out) + "\x1b[0m")
        sys.stdout.flush()


def duration(secs):
    secs = int(secs)
    return f"{secs // 3600}h {secs // 60 % 60:02d}m" if secs >= 3600 else f"{secs // 60}m {secs % 60:02d}s"


def screen(s, info, error, t, rot):
    W, H = os.get_terminal_size()
    sc, spin = Screen(), SPIN[int(t * 8) % len(SPIN)]
    code = re.split(r"[-#]", info["server"] or "")[0].upper()
    place = PLACES.get(code)
    R = max(4, min(12, H - 6, (W - 44) // 2))
    sc.pixels(globe(R, rot, s, place[1:] if place and s == "connected" else None, t), R + 3, H // 2 - 1)
    x = 2 * R + 8
    pill, colour, line = {
        "connected": (" ● PROTECTED ", OK, "your traffic is encrypted through Proton"),
        "connecting": (f" {spin} CONNECTING ", WAIT, "Proton picks the fastest free server"),
        "disconnecting": (f" {spin} DISCONNECTING ", WAIT, "closing the tunnel"),
        "missing": (" ✕ NOT SET UP ", BAD, "open the Proton app once and sign in"),
    }.get(s, (" ○ UNPROTECTED ", BAD, "this Wi-Fi can see what you visit"))
    sc.text(x, 1, pill, (16, 16, 26), colour, True)
    sc.text(x, 3, line, INK)
    rows = [("Server", info["server"] or "-"), ("Location", place[0] if place else "-"),
            ("Protocol", info["protocol"] or "-"), ("Server IP", info["ip"] or "-"),
            ("Connected", duration(time.time() - info["since"]) if s == "connected" and info["since"] else "-")]
    for i, (k, v) in enumerate(rows):
        sc.text(x, 5 + i, f"{k:<11}", MUTED)
        sc.text(x + 11, 5 + i, v[:max(4, W - x - 13)], INK if s == "connected" else MUTED)
    label, face = (("DISCONNECT", BAD) if s in ("connected", "connecting") else ("CONNECT", OK))
    if s in ("connecting", "disconnecting"):
        label, face = f"{spin} {'CANCEL' if s == 'connecting' else 'WAIT'}", mix(WAIT, BG, 0.25)
    bw, by = min(28, W - x - 2), 11
    for row in range(3):                                             # the big button
        sc.text(x, by + row, " " * bw, (16, 16, 26), face)
    sc.text(x + (bw - len(label)) // 2, by + 1, label, (16, 16, 26), face, True)
    sc.buttons["toggle"] = (x, by, x + bw - 1, by + 2)
    if error:
        sc.text(x, by + 4, error[:W - x - 2], BAD)
    sc.text(2, H - 1, "enter or click the button  ·  q close", MUTED)
    sc.flush(W, H)
    return sc


def popup(sock):
    job = {"thread": None, "error": "", "want": None, "done_at": 0.0}
    info = [details()]

    def act(want):
        def work():
            if want == "connected":
                err = start_connect() or wait_connected()
            else:
                err = disconnect()
            info[0] = details()
            job["error"] = err
            job["done_at"] = time.time()
            refresh_bar(sock)
        job.update(want=want, error="", done_at=0.0, thread=threading.Thread(target=work, daemon=True))
        job["thread"].start()

    def busy():
        return job["thread"] is not None and job["thread"].is_alive()

    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    tty.setraw(fd)
    sys.stdout.write("\x1b[?25l\x1b[?1000h\x1b[?1006h\x1b[2J")
    start, rot, last = time.time(), 0.0, time.time()
    try:
        while True:
            now = time.time()
            s = status()
            if busy():
                s = "connecting" if job["want"] == "connected" else "disconnecting"
            code = re.split(r"[-#]", info[0]["server"] or "")[0].upper()
            target = PLACES.get(code, (None, 0, 0))[2] if s == "connected" else None
            dt, last = now - last, now
            if target is None:                                       # drift, or turn to face the server
                rot = (rot + dt * 18) % 360
            else:
                rot += ((target - rot + 180) % 360 - 180) * min(1.0, dt * 2.5)
            sc = screen(s, info[0], job["error"], now - start, rot)
            if job["done_at"] and not job["error"] and now - job["done_at"] > 1.6:
                return                                              # done: close by itself
            if not select.select([fd], [], [], 0.08)[0]:
                continue
            key = os.read(fd, 256)
            if key[:1] in (b"q", b"\x03") or key == b"\x1b":
                return
            m = re.search(rb"\x1b\[<(\d+);(\d+);(\d+)M", key)
            hit = False
            if m and int(m[1]) & 3 == 0 and not int(m[1]) & 96:
                x0, y0, x1, y1 = sc.buttons["toggle"]
                hit = x0 <= int(m[2]) - 1 <= x1 and y0 <= int(m[3]) - 1 <= y1
            if busy():
                continue
            if hit or key[:1] in (b"\r", b"\n", b" "):
                act("disconnected" if s in ("connected", "connecting") else "connected")
            elif key[:1] == b"c":
                act("connected")
            elif key[:1] == b"d":
                act("disconnected")
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
        sys.stdout.write("\x1b[?1000l\x1b[?1006l" + RESET + "\x1b[?25h\x1b[2J\x1b[H")
        sys.stdout.flush()


def main(argv):
    sock = ""
    if len(argv) >= 2 and argv[0] == "-S":
        sock, argv = argv[1], argv[2:]
    cmd = argv[0] if argv else "popup"
    if cmd == "badge":
        print(badge())
    elif cmd == "status":
        print(status())
    elif cmd == "on":
        err = start_connect() or wait_connected()
        print(err or f"connected{' · ' + server() if server() else ''}")
        return 1 if err else 0
    elif cmd == "off":
        err = disconnect()
        print(err or "disconnected")
        return 1 if err else 0
    elif cmd == "popup":
        popup(sock)
    else:
        print(__doc__.strip())
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(130)
