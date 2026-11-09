#!/usr/bin/env python3
"""play: YouTube (or any video) in a crisp mini-player docked over the right side of your
sakura desk, above the bonsai.

    play <youtube link>     play a link
    play <search words>     search YouTube and play the top result
    play pause              pause / resume
    play stop               close the player
    play dock               put the player back in place (e.g. after moving the window)

Hover the player for mpv's controls. It never takes your keyboard away from the shell.
"""
import json, os, shutil, socket, subprocess, sys, time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from scene import desk_box  # noqa: E402

SOCK = os.path.expanduser("~/.cache/sakura/player.sock")
TITLE_BAR = 30                                                     # points: macOS window title bar


def terminal_window():
    """Front Terminal window: bounds in points (left, top, right, bottom) and its size in cells."""
    script = ('tell application "Terminal" to tell front window to return (bounds) & '
              '{number of columns of selected tab, number of rows of selected tab}')
    out = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=5).stdout
    nums = [int(v) for v in out.replace(",", " ").split()]
    if len(nums) != 6 or nums[4] <= 0 or nums[5] <= 0:
        raise RuntimeError("couldn't read the Terminal window's position")
    return nums[:4], nums[4], nums[5]


def screen_metrics():
    """(Retina factor, menu bar height). Terminal reports points from the top of the screen;
    mpv's --geometry wants physical pixels measured from below the menu bar."""
    js = ('ObjC.import("AppKit"); const s = $.NSScreen.mainScreen; '
          '[s.backingScaleFactor, s.frame.size.height - s.visibleFrame.origin.y - s.visibleFrame.size.height].join(" ")')
    out = subprocess.run(["osascript", "-l", "JavaScript", "-e", js], capture_output=True, text=True, timeout=5).stdout
    try:
        scale, menu = (float(v) for v in out.split())
        return max(1.0, scale), max(0.0, menu)
    except ValueError:
        return 2.0, 0.0


def dock_geometry():
    """The free space right of the shell box, near the top: 16:9, sized to fit (in mpv's pixels)."""
    (left, top, right, bottom), cols, rows = terminal_window()
    cw, rh = (right - left) / cols, (bottom - top - TITLE_BAR) / rows
    bx, _, bw, _ = desk_box(cols, rows)
    first_col = bx + bw + 2
    if cols - first_col - 2 >= 20:
        w, x = (cols - first_col - 2) * cw, left + first_col * cw
    else:                                                          # no room beside the box: corner
        w = (right - left) * 0.4
        x = right - w - 12
    h = min(w * 9 / 16, (bottom - top - TITLE_BAR) * 0.45)
    w, (k, menu) = h * 16 / 9, screen_metrics()
    y = max(0.0, top + TITLE_BAR + rh - menu)
    return f"{round(w * k)}x{round(h * k)}+{round(x * k)}+{round(y * k)}"


def ipc(*command):
    """Send one command to the running player and return its reply; None if there's no player.
    mpv also streams event messages on the socket, so read until the reply to *our* request."""
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(1.5)
            s.connect(SOCK)
            s.sendall((json.dumps({"command": list(command), "request_id": 7}) + "\n").encode())
            buf = b""
            while True:
                chunk = s.recv(65536)
                if not chunk:
                    return None
                buf += chunk
                for line in buf.decode(errors="replace").splitlines():
                    try:
                        msg = json.loads(line)
                    except ValueError:
                        continue
                    if msg.get("request_id") == 7:
                        return msg if msg.get("error") == "success" else None
    except OSError:
        return None


def start(target, at=None):
    if ipc("get_property", "pid"):                                 # one player at a time
        ipc("quit")
        time.sleep(0.4)
    extra = [f"--start=+{at:.1f}"] if at else []
    os.makedirs(os.path.dirname(SOCK), exist_ok=True)
    if not target.startswith(("http://", "https://", "ytdl://", "av://", "/", "~")):
        target = "ytdl://ytsearch1:" + target                     # plain words: search YouTube
    try:
        geometry = dock_geometry()
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError) as e:
        print(f"play: {e}; opening it in the top-right corner instead")
        geometry = "640x360-24+64"
    subprocess.Popen(
        [shutil.which("mpv") or "/opt/homebrew/bin/mpv", "--ontop", "--no-border", f"--geometry={geometry}",
         "--focus-on=never", "--macos-app-activation-policy=accessory", "--force-window=immediate",
         "--keep-open=no", f"--input-ipc-server={SOCK}", "--ytdl-format=bv*[height<=720]+ba/b[height<=720]/b",
         "--title=sakura · ${media-title}", "--no-terminal", *extra, os.path.expanduser(target)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    print("playing ▶  (play pause · play stop · play dock)")


def main(args):
    if not args or args[0] in ("-h", "--help", "help"):
        print(__doc__.strip())
        return 0
    if not shutil.which("mpv") and not os.path.exists("/opt/homebrew/bin/mpv"):
        print("play: mpv isn't installed (brew install mpv)")
        return 1
    cmd = args[0].lower()
    if cmd in ("pause", "stop", "dock") and len(args) == 1:
        if not ipc("get_property", "pid"):
            print("play: nothing is playing")
            return 1
        if cmd == "pause":
            ipc("cycle", "pause")
        elif cmd == "stop":
            ipc("quit")
        else:                    # mpv can't move its window on macOS: reopen in place, same second
            path = (ipc("get_property", "path") or {}).get("data")
            at = (ipc("get_property", "time-pos") or {}).get("data")
            if path:
                start(path, at)
        return 0
    start(" ".join(args))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
