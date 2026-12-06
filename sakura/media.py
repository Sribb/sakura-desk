#!/usr/bin/env python3
"""sakura media: the bar's [ ♪ media ] panel. What's playing in the docked mini-player (play.py),
pause / stop / dock, one-click stations, and your yt-downloader library.

    media.py            the panel (a popup on the shell server)
    media.py badge      the bar button: ♪ when something's playing, ‖ when it's paused

Click a station or a video to play it in the mini-player; ↑↓ or the wheel scroll the library and
enter plays the highlighted one. space pauses, s stops, q closes.
"""
import os, re, subprocess, sys, threading, time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from panel import AMBER, DIM, FAINT, GOLD, GREEN, INK, MINT, PINK, SKY, Panel, button, clip  # noqa: E402

# Personal bits, in one place (the open-source desk reads these from settings instead).
STATIONS = (("lofi", "lofi hip hop radio beats to relax study to live"),
            ("jazz", "coffee shop jazz relaxing live"),
            ("rain", "rain sounds for sleeping 10 hours"),
            ("piano", "studio ghibli piano relaxing"))
LIBRARY = os.environ.get("SAKURA_MEDIA_LIBRARY") or os.path.expanduser("~/yt-downloader/downloads")
EXTS = {".mp4", ".mkv", ".webm", ".mov", ".m4v", ".avi", ".mp3", ".m4a", ".opus", ".flac", ".wav", ".aac"}
PLAY = os.path.join(HERE, "play.py")


def player():
    """(title, paused) of what the mini-player has on, or None."""
    try:
        import play
        if not play.ipc("get_property", "pid"):
            return None
        title = (play.ipc("get_property", "media-title") or {}).get("data") or "something"
        return title, bool((play.ipc("get_property", "pause") or {}).get("data"))
    except Exception:
        return None


def badge():
    p = player()
    if not p:
        return "#[fg=#c9a8e8][ ♪ media ]"
    return f"#[fg=#c9a8e8][ #[fg={'#f2d37e' if p[1] else '#9be3a5'}]{'‖' if p[1] else '♪'}#[fg=#c9a8e8] media ]"


def nice(name):
    """'_The_determinant_Chapter_6_Essence [Ip3X9LOh2dk].mp4' → 'The determinant Chapter 6 Essence'."""
    name = re.sub(r"\s*\[[\w-]{6,}\]$", "", os.path.splitext(name)[0])
    return re.sub(r"\s+", " ", name.replace("_", " ")).strip() or name


def library():
    """[(folder, title, path)] newest first."""
    items = []
    for root, dirs, files in os.walk(LIBRARY):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for f in files:
            if os.path.splitext(f)[1].lower() in EXTS and not f.startswith("."):
                path = os.path.join(root, f)
                rel = os.path.relpath(root, LIBRARY)
                try:
                    t = os.stat(path).st_mtime
                except OSError:
                    continue
                items.append((t, "" if rel == "." else nice(rel), nice(f), path))
    items.sort(key=lambda i: (i[1], i[2]))
    return [(folder, title, path) for _, folder, title, path in items]


def play(*args):
    subprocess.Popen([sys.executable, PLAY, *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


class Media:
    def __init__(self):
        self.items, self.sel, self.top, self.now = library(), 0, 0, None
        threading.Thread(target=self.poll, daemon=True).start()

    def poll(self):
        while True:
            self.now = player()
            time.sleep(1)

    def act(self, a, p):
        kind, _, arg = a.partition(":")
        if kind == "station":
            name, words = next(s for s in STATIONS if s[0] == arg)
            play(words)
            p.say(f"finding {name} on YouTube… (streams take a few seconds to start)", DIM)
        elif kind == "item":
            self.sel = int(arg)
            folder, title, path = self.items[self.sel]
            play(path)
            p.say(f"playing {title}", GREEN)
        elif kind in ("pause", "stop", "dock"):
            if self.now is None:
                p.say("nothing is playing", AMBER)
            else:
                play(kind)
                if kind == "stop":
                    self.now = None
        return None

    def key(self, ch, p):
        n = len(self.items)
        if ch in ("up", "k") and n:
            self.sel = max(0, self.sel - 1)
        elif ch in ("down", "j") and n:
            self.sel = min(n - 1, self.sel + 1)
        elif ch in ("\r", "\n") and n:
            return self.act(f"item:{self.sel}", p)
        elif ch == " ":
            return self.act("pause", p)
        elif ch == "s":
            return self.act("stop", p)
        return None

    def build(self, p, W, H):
        p.line()
        now = self.now
        if now:
            title, paused = now
            p.line((" now      ", DIM), ("‖ " if paused else "♪ ", AMBER if paused else GREEN),
                   (clip(title, max(10, W - 50)), INK), ("   ", DIM),
                   button("▶ play" if paused else "‖ pause", MINT, "pause"), (" ", DIM),
                   button("■ stop", PINK, "stop"), (" ", DIM), button("⌂ dock", SKY, "dock"))
        else:
            p.line((" now      ", DIM), ("nothing playing", FAINT))
        p.rule(W)
        row = [(" stations ", DIM)]
        for name, _ in STATIONS:
            row += [button(f"▶ {name}", GOLD, f"station:{name}"), (" ", DIM)]
        p.line(*row)
        p.line()
        n = len(self.items)
        p.line((" library  ", DIM), (f"{n} video{'s' * (n != 1)} in {LIBRARY.replace(os.path.expanduser('~'), '~')}", FAINT))
        rows = max(1, H - len(p.rows) - 2)
        self.top = min(max(self.top, self.sel - rows + 1), self.sel, max(0, n - rows))
        for i in range(self.top, min(n, self.top + rows)):
            folder, title, _ = self.items[i]
            here = i == self.sel
            p.line(("  ▸ " if here else "    ", PINK if here else DIM),
                   (clip(f"{folder} › " if folder else "", 26), FAINT, f"item:{i}"),
                   (clip(title, W - 6 - min(26, len(folder) + 3 if folder else 0)), INK if here else DIM, f"item:{i}"))
        if not n:
            p.line(("    no downloads yet", FAINT))


def main(argv):
    if argv[:1] == ["badge"]:
        print(badge())
        return 0
    m, p = Media(), Panel()
    p.run(m.build, lambda a: m.act(a, p), lambda ch: m.key(ch, p), fps=4)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception:
        if sys.argv[1:2] == ["badge"]:
            print("#[fg=#c9a8e8][ ♪ media ]")
        sys.exit(0)
