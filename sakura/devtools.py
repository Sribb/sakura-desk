#!/usr/bin/env python3
"""sakura dev tools: euphoria-native's control panel, behind the bar's [ ⚙ dev ] button.

    devtools.py badge                  the bar button (status line: reads the cache, never waits)
    devtools.py -S SOCKET SESSION      the panel (a popup on the shell server)
    devtools.py refresh [--full]       re-read git/EAS, and re-run tsc + lint when the code changed
    devtools.py ran NAME STATUS        (inside a run tab) mark it ✓ / ✗ when its command finishes

The panel: tsc + lint health, git and the latest EAS build, Metro (start it or jump to its tab),
deep links into the simulator, and the quick commands (npm run check, asc:preflight, eas build),
each in its own tab that renames itself ✓ or ✗ and rings when it's done.
tsc + lint take ~3 minutes together, so they run in the background (niced), at most every 30
minutes on their own and only when the code changed; [ ↻ recheck ] runs them now.
"""
import hashlib, json, os, shlex, shutil, socket, subprocess, sys, threading, time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
# Everything project-specific lives here (the open-source desk reads it from settings instead).
PROJECT = {
    "name": "euphoria-native",
    "path": os.environ.get("SAKURA_DEV_PROJECT") or os.path.expanduser("~/Organized/Projects/Euphoria/euphoria-native"),
    "scheme": "euphorianative",                                     # simulator deep links: scheme://route
    "links": (("home", "/"), ("courses", "/courses"), ("lesson", "/lesson"), ("shop", "/shop"),
              ("league", "/league"), ("settings", "/settings")),
    "metro": "npx expo start", "metro_port": 8081,
    "commands": (("check", "npm run check"), ("preflight", "npm run asc:preflight"),
                 ("eas build", "npx -y eas-cli build --platform ios --profile production")),
    "confirm": ("eas build",),                                      # starts a real cloud build: click twice
    "tsc": "npx tsc --noEmit -p .",
    "lint": "npx eslint src scripts -f json",
    "max_warnings": 45,                                             # same limit as `npm run check`
    "eas_list": "npx -y eas-cli build:list --limit 1 --json --non-interactive",
    "eas_login": "npx -y eas-cli login",
}
CACHE = os.environ.get("SAKURA_DEV_CACHE") or os.path.expanduser("~/.cache/sakura/dev.json")
TMUX = shutil.which("tmux") or "/opt/homebrew/bin/tmux"
HEALTH_EVERY, GIT_EVERY, EAS_EVERY = 30 * 60, 60, 15 * 60


# ---- the cache -------------------------------------------------------------------------------------
def load():
    try:
        with open(CACHE) as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def store(update):
    d = load()
    d.update(update)
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    tmp = f"{CACHE}.{os.getpid()}.tmp"
    with open(tmp, "w") as fh:
        json.dump(d, fh)
    os.replace(tmp, CACHE)
    return d


def sh(cmd, timeout=60, cwd=None):
    """(exit status, stdout + stderr) of a shell command in the project; never raises."""
    try:
        r = subprocess.run(cmd, shell=True, cwd=cwd or PROJECT["path"], capture_output=True, text=True,
                           timeout=timeout, stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout + r.stderr
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)


# ---- what the panel shows ----------------------------------------------------------------------------
def git_info():
    st, out = sh("git status --porcelain=v1 -b", 10)
    if st:
        return {"error": "not a git repo"}
    lines = out.splitlines()
    head = lines[0][3:] if lines and lines[0].startswith("## ") else ""
    branch = head.split("...")[0]
    ahead = behind = 0
    for part in head[head.find("[") + 1:head.rfind("]")].split(", ") if "[" in head else []:
        k, _, n = part.partition(" ")
        if n.isdigit():
            ahead, behind = (int(n), behind) if k == "ahead" else (ahead, int(n)) if k == "behind" else (ahead, behind)
    _, last = sh("git log -1 --format=%s%x09%ct", 10)
    subject, _, when = last.strip().partition("\t")
    return {"branch": branch, "ahead": ahead, "behind": behind, "changed": len(lines) - 1,
            "subject": subject, "when": int(when) if when.isdigit() else 0}


def fingerprint():
    """Changes whenever the code does: HEAD, which files are dirty, and when they last changed."""
    _, head = sh("git rev-parse HEAD", 10)
    _, dirty = sh("git status --porcelain=v1", 10)
    newest = 0.0
    for line in dirty.splitlines():
        path = os.path.join(PROJECT["path"], line[3:].split(" -> ")[-1].strip('"'))
        try:
            newest = max(newest, os.stat(path).st_mtime)
        except OSError:
            pass
    return hashlib.sha1(f"{head}{dirty}{newest}".encode()).hexdigest()


def health():
    """tsc and lint, the slow part (~3 minutes)."""
    st, out = sh(f"nice -n 15 {PROJECT['tsc']}", 600)
    errs = [l for l in out.splitlines() if "error TS" in l]
    tsc = {"ok": st == 0, "errors": len(errs) or (0 if st == 0 else 1), "first": (errs or [""])[0][:200]}
    st, out = sh(f"nice -n 15 {PROJECT['lint']}", 900)
    try:
        files = json.loads(out[out.find("["):out.rfind("]") + 1])
        e, w = sum(f.get("errorCount", 0) for f in files), sum(f.get("warningCount", 0) for f in files)
        lint = {"ok": e == 0 and w <= PROJECT["max_warnings"], "errors": e, "warnings": w}
    except (ValueError, TypeError, AttributeError):
        lint = {"ok": False, "errors": None, "warnings": None, "first": out.strip().splitlines()[-1:] or [""]}
    return tsc, lint


def eas_info():
    st, out = sh(PROJECT["eas_list"], 120)
    if "not logged in" in out.lower() or "log in" in out.lower() and st:
        return {"error": "not signed in"}
    try:
        b = json.loads(out[out.find("["):out.rfind("]") + 1])[0]
    except (ValueError, IndexError, TypeError, KeyError):
        return {"error": "couldn't reach EAS" if st else "no builds yet"}
    when = b.get("completedAt") or b.get("updatedAt") or b.get("createdAt") or ""
    try:
        import datetime
        t = datetime.datetime.fromisoformat(when.replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError):
        t = 0
    return {"status": str(b.get("status", "?")).lower(), "platform": str(b.get("platform", "")).lower(),
            "profile": b.get("buildProfile", ""), "version": b.get("appVersion", ""),
            "build": b.get("appBuildVersion", ""), "when": t}


def refresh(full=False):
    """Bring the cache up to date. Cheap parts always; tsc + lint when the code changed (or --full)."""
    lock = CACHE + ".lock"
    for _ in range(20 if full else 1):                              # a recheck waits out a quick refresh
        try:
            busy = time.time() - os.stat(lock).st_mtime < 20 * 60
        except OSError:
            busy = False
        if not busy:
            break
        time.sleep(1)
    else:
        return                                                      # another refresh is running
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    open(lock, "w").close()
    checking = False
    try:
        d, now = load(), time.time()
        store({"git": git_info(), "git_at": now})
        fp = fingerprint()
        if full or (fp != d.get("fingerprint") and now - d.get("checked_at", 0) > HEALTH_EVERY):
            checking = True
            store({"checking": now})
            tsc, lint = health()
            store({"tsc": tsc, "lint": lint, "fingerprint": fp, "checked_at": time.time()})
        if full or now - d.get("eas_at", 0) > EAS_EVERY:
            store({"eas": eas_info(), "eas_at": time.time()})
    finally:
        if checking:
            store({"checking": 0})
        try:
            os.remove(lock)
        except OSError:
            pass


def checking(d):
    """Is a tsc + lint run going right now? (A crashed one stops counting after 15 minutes.)"""
    return bool(d.get("checking")) and time.time() - d["checking"] < 15 * 60


def refresh_soon(full=False):
    subprocess.Popen([sys.executable, os.path.realpath(__file__), "refresh", *(["--full"] if full else [])],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


def badge():
    """The bar button, as tmux style codes: ✓ healthy, ✗ n errors, ◌ checking, plain when unknown."""
    d = load()
    if time.time() - d.get("git_at", 0) > GIT_EVERY:
        refresh_soon()
    label = "#[fg=#e0c48c][ ⚙ dev"
    tsc, lint = d.get("tsc") or {}, d.get("lint") or {}
    if checking(d):
        return f"{label} #[fg=#f2d37e]◌#[fg=#e0c48c] ]"
    if not tsc:
        return f"{label} ]"
    if tsc.get("ok") and lint.get("ok"):
        return f"{label} #[fg=#9be3a5]✓#[fg=#e0c48c] ]"
    n = (tsc.get("errors") or 0) + (lint.get("errors") or 0)
    return f"{label} #[fg=#ff8a8a]✗{f' {n}' if n else ''}#[fg=#e0c48c] ]"


# ---- live: Metro and the simulator -------------------------------------------------------------------
def metro_running():
    try:
        with socket.create_connection(("127.0.0.1", PROJECT["metro_port"]), timeout=0.3) as s:
            s.sendall(b"GET /status HTTP/1.0\r\n\r\n")
            s.settimeout(0.5)
            return b"packager-status:running" in s.recv(4096)
    except OSError:
        return False


def booted_sim():
    try:
        out = subprocess.run(["xcrun", "simctl", "list", "devices", "booted", "-j"], capture_output=True,
                             text=True, timeout=5, stdin=subprocess.DEVNULL).stdout
        for devs in json.loads(out).get("devices", {}).values():
            for dv in devs:
                if dv.get("state") == "Booted":
                    return dv.get("name", "simulator")
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return None


# ---- run tabs ----------------------------------------------------------------------------------------
def slug(name):
    return "".join(c if c.isalnum() else "-" for c in name.lower()).strip("-")


def ran(name, status):
    """Inside a run tab, once its command exits: rename the tab ✓/✗, remember it, and ring."""
    ok = status == "0"
    store({f"run:{slug(name)}": {"ok": ok, "at": time.time()}})
    pane, server = os.environ.get("TMUX_PANE"), os.environ.get("TMUX", "").split(",")[0]
    if pane and server:
        subprocess.run([TMUX, "-S", server, "rename-window", "-t", pane, f"{'✓' if ok else '✗'} {name}"],
                       capture_output=True)
    print(f"\n\x1b[1;38;2;{'155;227;165' if ok else '255;138;138'}m{'✓' if ok else '✗'} {name} "
          f"{'finished' if ok else f'failed (exit {status})'}\x1b[0m\a")


class Dev:
    """The panel: state, what each button does, and drawing."""

    def __init__(self, sock, session):
        self.sock, self.session, self.armed, self.live = sock, session, None, {"metro": None, "sim": None}
        threading.Thread(target=self.poll, daemon=True).start()
        d = load()
        if time.time() - d.get("checked_at", 0) > 10 * 60 or not d.get("eas_at"):
            refresh_soon()

    def poll(self):
        while True:
            self.live = {"metro": metro_running(), "sim": booted_sim()}
            time.sleep(3)

    def tmux(self, *args):
        return subprocess.run([TMUX, "-S", self.sock, *args], capture_output=True, text=True).stdout.strip()

    def tab(self, name, cmd):
        """A new tab in this window's session, in the project, running cmd; the desk switches to it."""
        here = ["-t", f"={self.session}:"] if self.session else []
        self.tmux("new-window", *here, "-n", name, "-c", PROJECT["path"], cmd)

    def find_tab(self, name):
        for line in self.tmux("list-windows", "-t", "sakura-home", "-F", "#{window_id}\t#{window_name}").splitlines():
            wid, _, wname = line.partition("\t")
            if wname.split(" ", 1)[-1] == name:
                return wid
        return None

    def act(self, a, p):
        kind, _, arg = a.partition(":")
        if kind == "metro":
            wid = self.find_tab("metro")
            if wid:
                self.tmux("select-window", "-t", f"={self.session}:{wid}" if self.session else wid)
            else:
                self.tab("metro", f'{PROJECT["metro"]}; exec "${{SHELL:-/bin/zsh}}" -l')
            return "close"
        if kind == "link":
            if not self.live["sim"]:
                p.say("no simulator is booted: [ boot ] starts one", AMBER)
                return None
            url = f"{PROJECT['scheme']}://{arg.lstrip('/')}"
            r = subprocess.run(["xcrun", "simctl", "openurl", "booted", url], capture_output=True, text=True, timeout=10)
            p.say(f"opened {url} in {self.live['sim']}" if r.returncode == 0 else f"couldn't open {url}", GREEN if r.returncode == 0 else RED)
        elif kind == "boot":
            subprocess.Popen(["open", "-a", "Simulator"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            p.say("starting the simulator…", DIM)
        elif kind == "recheck":
            refresh_soon(full=True)
            p.say("checking tsc + lint (about 3 minutes; the ⚙ dev button shows ◌ meanwhile)", DIM)
        elif kind == "login":
            self.tab("eas login", f'{PROJECT["eas_login"]}; exec "${{SHELL:-/bin/zsh}}" -l')
            return "close"
        elif kind == "run":
            name, cmd = next((n, c) for n, c in PROJECT["commands"] if n == arg)
            if name in PROJECT["confirm"] and self.armed != name:
                self.armed = name
                p.say(f"{name} starts a real cloud build: click it again to go", AMBER)
                return None
            me = shlex.quote(os.path.realpath(__file__))
            store({f"run:{slug(name)}": {"ok": None, "at": time.time()}})
            self.tab(f"◌ {name}", f'{cmd}; python3 {me} ran {shlex.quote(name)} $?; exec "${{SHELL:-/bin/zsh}}" -l')
            return "close"
        self.armed = None
        return None

    def build(self, p, W, H):
        d, now = load(), time.time()
        g, tsc, lint, eas = d.get("git") or {}, d.get("tsc") or {}, d.get("lint") or {}, d.get("eas") or {}
        p.line()
        head = [(f" {PROJECT['name']}", GOLD)]
        if g.get("branch"):
            head += [(f"   {g['branch']}", PINK), (f" ↑{g['ahead']}" if g.get("ahead") else "", MINT),
                     (f" ↓{g['behind']}" if g.get("behind") else "", AMBER),
                     (f" · {g['changed']} changed" if g.get("changed") else " · clean", DIM)]
        used = sum(len(s[0]) for s in head)
        p.line(*head, (" " * max(1, W - used - 15), DIM), button("↻ recheck", SKY, "recheck"))
        p.rule(W)

        def mark(x, ok_text, bad_text):
            if not x:
                return [("not checked yet", FAINT)]
            return [("✓ ", GREEN), (ok_text, INK)] if x.get("ok") else [("✗ ", RED), (bad_text, RED)]
        tw = tsc.get("errors")
        p.line((" health   ", DIM), ("tsc ", DIM), *mark(tsc, "no errors", f"{tw} error{'s' * (tw != 1)}"),
               ("     lint ", DIM), *mark(lint, f"{lint.get('errors')} errors · {lint.get('warnings')} warnings",
                                        f"{lint.get('errors')} errors · {lint.get('warnings')} warnings"))
        if checking(d):
            p.line(("          ", DIM), ("◌ checking… (tsc + lint take about 3 minutes)", AMBER))
        elif tsc.get("first") and not tsc.get("ok"):
            p.line(("          ", DIM), (tsc["first"], FAINT))
        else:
            p.line(("          ", DIM), (f"checked {ago(d.get('checked_at'), now)}" if d.get("checked_at") else "", FAINT))
        if g.get("subject"):
            p.line((" git      ", DIM), (f"“{g['subject']}”", INK), (f"  {ago(g.get('when'), now)}", FAINT))
        else:
            p.line((" git      ", DIM), (g.get("error", "reading…"), FAINT))
        if eas.get("error") == "not signed in":
            p.line((" eas      ", DIM), ("not signed in to Expo  ", AMBER), button("sign in", SKY, "login"))
        elif eas.get("status"):
            col = GREEN if eas["status"] == "finished" else RED if eas["status"] in ("errored", "canceled") else AMBER
            p.line((" eas      ", DIM), (f"{'✓' if col == GREEN else '✗' if col == RED else '◌'} {eas['status']}", col),
                   (f"  {eas['platform']} {eas['profile']} · {eas['version']} ({eas['build']})", INK),
                   (f"  {ago(eas.get('when'), now)}", FAINT))
        else:
            p.line((" eas      ", DIM), (eas.get("error", "reading…"), FAINT))
        p.line()
        m, sim = self.live["metro"], self.live["sim"]
        p.line((" metro    ", DIM),
               *(([("● running", GREEN), (f" on :{PROJECT['metro_port']}   ", DIM), button("▶ go to its tab", MINT, "metro")])
                 if m else [("○ not running   " if m is False else "…   ", DIM), button("▶ start metro", MINT, "metro")]))
        p.line((" sim      ", DIM), *(([(f"● {sim}", GREEN)]) if sim else
                                     [("○ none booted   " if sim is None and m is not None else "…   ", DIM), button("boot", MINT, "boot")]))
        links = [(" " * 10, DIM)]
        for name, route in PROJECT["links"]:
            links += [button(name, PINK if sim else FAINT, f"link:{route}"), (" ", DIM)]
        p.line(*links)
        p.line()
        runs = [(" run      ", DIM)]
        for name, _ in PROJECT["commands"]:
            r = d.get(f"run:{slug(name)}") or {}
            st = ("" if not r else " ◌" if r.get("ok") is None else " ✓" if r["ok"] else " ✗")
            armed = self.armed == name
            runs += [button(f"▶ {name}{' ?' if armed else ''}", RED if armed else GOLD, f"run:{name}"),
                     (st, GREEN if r.get("ok") else RED if r.get("ok") is False else AMBER), ("  ", DIM)]
        p.line(*runs)
        p.line(("          each opens in its own tab, renamed ✓ or ✗ when it's done", FAINT))


def panel(sock, session):
    from panel import Panel
    dev, p = Dev(sock, session), Panel()
    keys = {"m": "metro", "r": "recheck", "b": "boot", "c": "run:check", "p": "run:preflight", "e": "run:eas build"}
    keys.update({str(i + 1): f"link:{route}" for i, (_, route) in enumerate(PROJECT["links"])})
    p.run(dev.build, lambda a: dev.act(a, p), lambda ch: dev.act(keys[ch], p) if ch in keys else None, fps=3)


from panel import AMBER, DIM, FAINT, GOLD, GREEN, INK, MINT, PINK, RED, SKY, ago, button  # noqa: E402


def main(argv):
    if argv[:1] == ["badge"]:
        print(badge())
    elif argv[:1] == ["refresh"]:
        refresh(full="--full" in argv)
    elif argv[:1] == ["ran"] and len(argv) == 3:
        ran(argv[1], argv[2])
    elif argv[:1] == ["-S"] and len(argv) >= 2:
        panel(argv[1], argv[2] if len(argv) > 2 else "")
    else:
        print(__doc__.strip())
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception:                                               # a bar button must never crash loudly
        if sys.argv[1:2] == ["badge"]:
            print("#[fg=#e0c48c][ ⚙ dev ]")
        sys.exit(0)
