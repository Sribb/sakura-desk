#!/usr/bin/env python3
"""sakura bar: the clickable button bar inside the desk's shell box (an inner-tmux status line).

    bar.py tab PROFILE                      quota badge for a tab, e.g. "▓▓▓▓░ 77%" (status line)
    bar.py -S SOCKET click RANGE CLIENT SESSION   a bar button was clicked: new | best | shell | accounts | vpn | rename | close | hide
                                            | dev | media | projects (popup panels: devtools.py, media.py, projects.py)
                                            | split | tabs | gN (tabs.py) | mode (desk.sh mode)
    bar.py -S SOCKET new PROFILE            open a tab running Claude on PROFILE
    bar.py -S SOCKET best                   open a tab on the Claude account with the most headroom

Quotas come from `clausona list --json`, cached in ~/.cache/sakura/quota.json and refreshed in the
background at most every 2 minutes, so the status line never waits on the network.
Overrides (used by tests): SAKURA_CLAUDE_CMD (default "clausona run {profile}"),
SAKURA_ACCOUNTS_CMD (default "clausona use").
"""
import json, os, shlex, shutil, subprocess, sys, time

CACHE = os.path.expanduser("~/.cache/sakura/quota.json")
PANELS = {                                                          # button → (script, width, height, colour, title)
    "dev": ("devtools.py", 84, 21, "#e0c48c", " ⚙ euphoria-native "),
    "media": ("media.py", 84, 24, "#c9a8e8", " ♪ media "),
    "projects": ("projects.py", 84, 26, "#f4b6cc", " ◇ projects "),
}
TMUX = shutil.which("tmux") or "/opt/homebrew/bin/tmux"
GREEN, GOLD, RED, DIM = "#9be3a5", "#f2d37e", "#ff8a8a", "#8f7f88"


def profiles():
    """Claude profiles from the cache (refreshing it in the background when stale)."""
    try:
        age = time.time() - os.stat(CACHE).st_mtime
    except OSError:
        age = 1e9
    if age > 120:
        refresh()
    try:
        with open(CACHE) as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return []
    return [p for p in data if isinstance(p, dict) and p.get("tool") == "claude" and p.get("name")]


def refresh():
    lock = CACHE + ".lock"
    try:
        if time.time() - os.stat(lock).st_mtime < 60:              # a refresh is already running
            return
    except OSError:
        pass
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    open(lock, "w").close()
    tmp = shlex.quote(CACHE + ".tmp")
    subprocess.Popen(["sh", "-c", f"clausona list --json --no-renew > {tmp} 2>/dev/null && mv {tmp} "
                      f"{shlex.quote(CACHE)}; rm -f {shlex.quote(lock)}"],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


def usage(p):
    """How used-up an account is: the worse of its 5-hour and weekly windows (None if unknown)."""
    q = p.get("quota") or {}
    vals = []
    for k in ("session", "weekly"):                                 # {"usedPercent": n, ...} or a bare n
        v = q.get(k)
        v = v.get("usedPercent") if isinstance(v, dict) else v
        if isinstance(v, (int, float)):
            vals.append(v)
    return max(vals) if vals and q.get("state", "ok") == "ok" else None


def badge(u):
    if u is None:
        return f"#[fg={DIM}]?"
    color = GREEN if u < 50 else GOLD if u < 80 else RED
    filled = min(5, round(u / 20))
    return f"#[fg={color}]{'▓' * filled}{'░' * (5 - filled)} {round(u)}%"


def short(name):
    return name.split(":", 1)[-1]


def addon(name):
    """Is this add-on on in your settings? (If the settings can't be read, everything stays on.)"""
    try:
        sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
        import config
        return config.addon(name)
    except Exception:
        return True


def tmux(sock, *args):
    return subprocess.run([TMUX, "-S", sock, *args], capture_output=True, text=True)


def new_tab(sock, profile, session=""):
    """Open a tab running Claude on `profile`, in (and focused for) the clicking window's session.
    When Claude exits, the tab drops to a normal shell instead of vanishing."""
    cmd = os.environ.get("SAKURA_CLAUDE_CMD", "clausona run {profile}").format(profile=shlex.quote(profile))
    target = ["-t", f"={session}:"] if session else []
    out = tmux(sock, "new-window", *target, "-P", "-F", "#{window_id}", "-n", short(profile),
               f'{cmd}; exec "${{SHELL:-/bin/zsh}}" -l').stdout.strip()
    if out:
        tmux(sock, "set-option", "-w", "-t", out, "@account", profile)


def best_profile():
    ranked = sorted((u, p["name"]) for p in profiles() for u in [usage(p)] if u is not None)
    return ranked[0][1] if ranked else None


def menu(sock, client, session):
    """ASCII menu of accounts with their quota; picking one opens a Claude tab on it."""
    me = f"{shlex.quote(os.path.realpath(__file__))} -S {shlex.quote(sock)}"
    tail = shlex.quote(session)
    items = []
    for i, p in enumerate(profiles()[:9]):
        u = usage(p)
        bar = "?" if u is None else f"{'▓' * min(5, round(u / 20))}{'░' * (5 - min(5, round(u / 20)))} {round(u):>3}%"
        cmd = f"run-shell -b \"python3 {me} new {shlex.quote(p['name'])} {tail}\""
        items += [f"{short(p['name']):<12} {bar}", str(i + 1), cmd]
    if not items:
        items += ["(no accounts found: run clausona list)", "", ""]
    items += ["", "", "",
              "✳ most headroom", "b", f"run-shell -b \"python3 {me} best {tail}\""]
    tmux(sock, "display-menu", "-c", client, "-x", "R", "-y", "S", "-T", "#[align=centre] open claude as… ", *items)


def main(argv):
    sock = os.environ.get("SAKURA_BAR_SOCKET", "")
    if len(argv) >= 2 and argv[0] == "-S":
        sock, argv = argv[1], argv[2:]
    if not argv:
        print(__doc__.strip())
        return 0
    cmd, rest = argv[0], argv[1:]
    if cmd == "tab":                                                # called by the status line: stay fast
        p = next((p for p in profiles() if p["name"] == (rest[0] if rest else "")), None)
        print(badge(usage(p)) if p else "")
        return 0
    if not sock:
        return 1
    if cmd == "new" and rest:
        new_tab(sock, rest[0], rest[1] if len(rest) > 1 else "")
    elif cmd == "best":
        name = best_profile()
        if name:
            new_tab(sock, name, rest[0] if rest else "")
        else:
            tmux(sock, "display-message", "no quota info yet; try again in a moment")
    elif cmd == "click" and len(rest) >= 2:
        what, client, session = rest[0], rest[1], (rest[2] if len(rest) > 2 else "")
        if what == "new" and not addon("accounts"):              # no accounts add-on: a plain Claude tab
            tmux(sock, "new-window", *(["-t", f"={session}:"] if session else []), "-n", "claude",
                 os.environ.get("SAKURA_PLAIN_CLAUDE_CMD", "claude") + '; exec "${SHELL:-/bin/zsh}" -l')
        elif what == "new":
            menu(sock, client, session)
        elif what == "best":
            main(["-S", sock, "best", session])
        elif what == "shell":                                       # a plain shell tab
            tmux(sock, "new-window", *(["-t", f"={session}:"] if session else []), "-n", "shell")
        elif what in ("rename", "close") and session:               # act on the current tab
            here = f"={session}:"
            label = tmux(sock, "display", "-p", "-t", here, "#{window_index} (#{window_name})").stdout.strip()
            if what == "rename":
                name = tmux(sock, "display", "-p", "-t", here, "#{window_name}").stdout.strip()
                tmux(sock, "command-prompt", "-t", client, "-p", f"rename tab {label} to:", "-I", name,
                     f"rename-window -t '{here}' -- '%%' ; set-option -w -t '{here}' @named 1")
            else:                                                   # asks first: a stray click can't kill a Claude
                tmux(sock, "confirm-before", "-t", client, "-p", f"close tab {label}? (y/n)",
                     f"kill-window -t '{here}'")
        elif what in ("split", "tabs") or (what[:1] == "g" and what[1:].isdigit()):   # tabs.py
            tabs = [sys.executable, os.path.join(os.path.dirname(os.path.realpath(__file__)), "tabs.py"), "-S", sock]
            args = (["viewmany", client, session] if what == "split" else ["menu", client, session]
                    if what == "tabs" else ["collapse", what])
            subprocess.run(tabs + args, stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
        elif what == "mode":                                        # terminal only <-> desk
            subprocess.Popen(["sh", os.path.join(os.path.dirname(os.path.realpath(__file__)), "desk.sh"), "mode", "toggle"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
        elif what == "hide" and session:                            # same as ctrl-], which stays as the fallback
            subprocess.run(["sh", os.path.join(os.path.dirname(os.path.realpath(__file__)), "desk.sh"), "hide",
                            session, client], stdin=subprocess.DEVNULL, capture_output=True, timeout=5)
        elif what == "accounts" and addon("accounts"):
            tmux(sock, "display-popup", "-c", client, "-E", "-w", "80%", "-h", "75%", "-b", "rounded",
                 "-S", "fg=#c8b6ff", "-T", " accounts ", os.environ.get("SAKURA_ACCOUNTS_CMD", "clausona use"))
        elif what == "vpn" and addon("vpn"):                                         # Proton VPN switch (vpn.py)
            vpn = os.path.join(os.path.dirname(os.path.realpath(__file__)), "vpn.py")
            tmux(sock, "display-popup", "-c", client, "-E", "-w", "76", "-h", "22", "-b", "rounded",
                 "-S", "fg=#a8d8c8", "-T", " vpn ", f"python3 {shlex.quote(vpn)} -S {shlex.quote(sock)}")
        elif what in PANELS:                                        # dev tools, media, projects (panel.py)
            script, w, h, colour, title = PANELS[what]
            path = os.path.join(os.path.dirname(os.path.realpath(__file__)), script)
            size = tmux(sock, "display", "-p", "-c", client, "#{client_width} #{client_height}").stdout.split()
            if len(size) == 2 and size[0].isdigit() and size[1].isdigit():  # never bigger than the box
                w, h = min(w, int(size[0])), min(h, int(size[1]))
            tmux(sock, "display-popup", "-c", client, "-E", "-w", str(w), "-h", str(h), "-b", "rounded",
                 "-S", f"fg={colour}", "-T", title,
                 f"python3 {shlex.quote(path)} -S {shlex.quote(sock)} {shlex.quote(session)}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception:                                               # a bar button must never crash loudly
        sys.exit(0)
