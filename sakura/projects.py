#!/usr/bin/env python3
"""sakura projects: the bar's [ ◇ projects ] panel. Your projects, the ones you touched last on
top; open Claude in one (on the account with the most headroom, like [ + claude ]) or a plain
shell there, as a new tab. Pinned shortcuts sit above the list, like Tiny Why's
[ ▶ make today's video ], which opens Claude in the video project with that prompt.

    projects.py -S SOCKET SESSION       the panel (a popup on the shell server)

Type to filter, ↑↓ or the wheel to move, enter opens Claude, tab opens a shell, esc closes.
"""
import os, re, shlex, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from panel import AMBER, DIM, FAINT, GOLD, INK, LILAC, MINT, PINK, Panel, ago, button, clip  # noqa: E402

# Personal bits, in one place (the open-source desk reads these from settings instead).
ROOTS = tuple(os.path.expanduser(p) for p in (os.environ.get("SAKURA_PROJECT_ROOTS") or "~/Organized/Projects").split(":"))
PINNED = (("tiny why", "~/video-project", "make today's video", "▶ make today's video"),)   # name, dir, prompt, label
TMUX = shutil.which("tmux") or "/opt/homebrew/bin/tmux"


CLAUDE_DIRS = [os.path.join(os.path.expanduser("~"), d, "projects") for d in (".claude", ".claude-euphoria")]


def recency(path):
    """When you last worked here: git activity, or the last Claude session run in this folder."""
    t = 0.0
    for p in (path, os.path.join(path, ".git", "index"), os.path.join(path, ".git", "HEAD"),
              os.path.join(path, ".git", "FETCH_HEAD")):
        try:
            t = max(t, os.stat(p).st_mtime)
        except OSError:
            pass
    key = re.sub(r"[^A-Za-z0-9]", "-", path)                     # how Claude Code names a folder's sessions
    for d in CLAUDE_DIRS:
        try:
            for e in os.scandir(os.path.join(d, key)):
                if e.name.endswith(".jsonl"):
                    t = max(t, e.stat().st_mtime)
        except OSError:
            pass
    return t


def projects():
    """[(name, where, path, last touched)] newest first. A folder holding git repos (and none of its
    own) is opened up: Euphoria/euphoria-native rather than Euphoria."""
    found = []
    for root in ROOTS:
        try:
            entries = sorted(os.scandir(root), key=lambda e: e.name.lower())
        except OSError:
            continue
        for e in entries:
            if e.name.startswith(".") or not e.is_dir():
                continue
            subs = []
            if not os.path.exists(os.path.join(e.path, ".git")):
                try:
                    subs = [s for s in os.scandir(e.path) if s.is_dir() and not s.name.startswith(".")
                            and os.path.exists(os.path.join(s.path, ".git"))]
                except OSError:
                    subs = []
            for s in subs or [e]:
                found.append((s.name, e.name + "/" if subs else "", s.path, recency(s.path)))
    found.sort(key=lambda f: -f[3])
    return found


class Projects:
    def __init__(self, sock, session):
        self.sock, self.session, self.all, self.query, self.sel, self.top = sock, session, projects(), "", 0, 0

    def shown(self):
        q = self.query.lower()
        return [p for p in self.all if q in (p[1] + p[0]).lower()] if q else self.all

    def tmux(self, *args):
        return subprocess.run([TMUX, "-S", self.sock, *args], capture_output=True, text=True).stdout.strip()

    def open(self, path, name, claude=True, prompt=None):
        here = ["-t", f"={self.session}:"] if self.session else []
        shell = 'exec "${SHELL:-/bin/zsh}" -l'
        if not claude:
            self.tmux("new-window", *here, "-n", name, "-c", path)
            return
        profile = None
        try:
            import bar
            profile = bar.best_profile()
        except Exception:
            pass
        run = f"clausona run {shlex.quote(profile)}" if profile else "clausona run claude"
        if prompt:
            run += f" -- {shlex.quote(prompt)}"
        wid = self.tmux("new-window", *here, "-P", "-F", "#{window_id}", "-n", name, "-c", path, f"{run}; {shell}")
        if wid and profile:
            self.tmux("set-option", "-w", "-t", wid, "@account", profile)

    def act(self, a, p):
        kind, _, arg = a.partition(":")
        if kind == "pin":
            name, path, prompt, _ = PINNED[int(arg)]
            path = os.path.expanduser(path)
            if not os.path.isdir(path):
                p.say(f"{path} isn't there", AMBER)
                return None
            self.open(path, name, prompt=prompt)
            return "close"
        if kind in ("claude", "shell"):
            name, _, path, _ = self.shown()[int(arg)]
            self.open(path, name, claude=kind == "claude")
            return "close"
        return None

    def key(self, ch, p):
        n = len(self.shown())
        if ch == "up":
            self.sel = max(0, self.sel - 1)
        elif ch == "down":
            self.sel = min(max(0, n - 1), self.sel + 1)
        elif ch in ("\r", "\n") and n:
            return self.act(f"claude:{self.sel}", p)
        elif ch == "\t" and n:
            return self.act(f"shell:{self.sel}", p)
        elif ch in ("\x7f", "\x08"):
            self.query, self.sel = self.query[:-1], 0
        elif ch.isprintable() and len(ch) == 1 and len(self.query) < 30:
            self.query, self.sel = self.query + ch, 0
        return None

    def build(self, p, W, H):
        p.line()
        row = [(" pinned   ", DIM)]
        for i, (name, path, _, label) in enumerate(PINNED):
            row += [(f"{name} ", FAINT), button(label, GOLD, f"pin:{i}"), ("   ", DIM)]
        p.line(*row)
        p.rule(W)
        p.line((" find     ", DIM), (self.query or "type to filter", INK if self.query else FAINT),
               ("▏", PINK))
        p.line()
        items = self.shown()
        self.sel = min(self.sel, max(0, len(items) - 1))
        rows = max(1, H - len(p.rows) - 1)
        self.top = min(max(self.top, self.sel - rows + 1), self.sel, max(0, len(items) - rows))
        now = time.time()
        nw = max(14, min(26, W - 52))
        for i in range(self.top, min(len(items), self.top + rows)):
            name, where, path, t = items[i]
            here = i == self.sel
            p.line(("  ▸ " if here else "    ", PINK if here else DIM),
                   (f"{clip(name, nw):<{nw}} ", INK if here else DIM, f"claude:{i}"),
                   (f"{clip(where, 14):<14} ", FAINT), (f"{ago(t, now):>8}   ", FAINT),
                   button("claude", PINK, f"claude:{i}"), (" ", DIM), button("shell", MINT, f"shell:{i}"))
        if not items:
            p.line(("    nothing matches", FAINT))


def main(argv):
    if argv[:1] != ["-S"] or len(argv) < 2:
        print(__doc__.strip())
        return 0
    pr, p = Projects(argv[1], argv[2] if len(argv) > 2 else ""), Panel()
    p.run(pr.build, lambda a: pr.act(a, p), lambda ch: pr.key(ch, p), fps=4, quit_keys=(b"\x1b", b"\x03"))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception:
        sys.exit(0)
