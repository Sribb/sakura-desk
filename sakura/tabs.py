#!/usr/bin/env python3
"""sakura tabs: Chrome-style tab tools for the desk's shell box (the inner tmux server).

    tabs.py -S SOCK menu CLIENT SESSION [WINDOW_ID]    the tab menu (right-click a tab, or [ ☰ tabs ])
    tabs.py -S SOCK splitmenu CLIENT SESSION [WINDOW_ID]  pick a tab to show beside this one
    tabs.py -S SOCK viewmany CLIENT SESSION             a picker: tick any tabs (or all) and see them at once
    tabs.py -S SOCK viewall SESSION                     every tab at once, in a grid
    tabs.py -S SOCK split SRC_WINDOW DST_WINDOW         show SRC beside DST (split view)
    tabs.py -S SOCK unsplit WINDOW                      every pane back to its own tab
    tabs.py -S SOCK newgroup CLIENT WINDOW              ask for a name, then put the tab in a new group
    tabs.py -S SOCK group WINDOW GID | ungroup WINDOW   join / leave a group
    tabs.py -S SOCK groupname GID NAME                  rename a group
    tabs.py -S SOCK collapse GID                        fold a group into its chip (click the chip again to open)
    tabs.py -S SOCK hide WINDOW | unhide WINDOW         hide a tab from the bar (it keeps running)
    tabs.py -S SOCK sync                                refresh what the bar shows (hooks call this)

Groups live in ~/.config/sakura/groups.json ({gid: {name, color, collapsed}}); each tab carries @group,
and sync copies the group's name, colour and folded state onto its tabs (@gname @gcolor @gcollapsed),
marks the first tab of each group (@gfirst, where the chip is drawn) and counts them (@gcount).
A group's tabs are kept side by side, like Chrome. Hidden and folded tabs keep running; the current tab
always shows. Split view: tmux panes. Each pane remembers its tab's name and account (@tab_name,
@tab_account) so unsplit gives every tab back exactly as it was.
"""
import json, os, shlex, shutil, subprocess, sys

TMUX = shutil.which("tmux") or "/opt/homebrew/bin/tmux"
STORE = os.environ.get("SAKURA_GROUPS", os.path.expanduser("~/.config/sakura/groups.json"))
HOME_SESSION = "sakura-home"
COLORS = ["#f4b6cc", "#a8d8c8", "#c8b6ff", "#e0c48c", "#96c4f0", "#ff9d8a", "#b8e08a", "#e8a8e0"]
ME = os.path.realpath(__file__)


def tmux(sock, *args):
    return subprocess.run([TMUX, "-S", sock, *args], capture_output=True, text=True)


def out(sock, *args):
    return tmux(sock, *args).stdout.strip()


def load():
    try:
        with open(STORE) as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(groups):
    os.makedirs(os.path.dirname(STORE), exist_ok=True)
    tmp = STORE + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(groups, fh, indent=1)
    os.replace(tmp, STORE)


def windows(sock, session=HOME_SESSION):
    """[(index, id, name, group, hidden, panes)] in bar order."""
    rows = out(sock, "list-windows", "-t", f"={session}", "-F",
               "#{window_index}\t#{window_id}\t#{window_name}\t#{@group}\t#{@hidden}\t#{window_panes}")
    res = []
    for line in rows.splitlines():
        parts = line.split("\t")
        if len(parts) == 6 and parts[0].isdigit():
            res.append((int(parts[0]), parts[1], parts[2], parts[3], parts[4] == "1", int(parts[5] or 1)))
    return sorted(res)


def setw(sock, win, opt, value=None):
    if value is None or value == "":
        tmux(sock, "set-option", "-wu", "-t", win, opt)
    else:
        tmux(sock, "set-option", "-w", "-t", win, opt, str(value))


def sync(sock):
    """Copy group facts onto tabs, drop groups with no tabs left, keep each group's tabs together."""
    groups = load()
    wins = windows(sock)
    if not wins:
        return
    # keep a group's tabs side by side: move strays right after the group's first tab
    for gid in groups:
        mine = [w for w in wins if w[3] == gid]
        for prev, w in zip(mine, mine[1:]):
            order = [x[1] for x in windows(sock)]
            if order.index(w[1]) != order.index(prev[1]) + 1:
                tmux(sock, "move-window", "-d", "-a", "-s", w[1], "-t", prev[1])
        wins = windows(sock)
    used = {w[3] for w in wins if w[3]}                              # tabs inside a view still belong to theirs
    used |= set(out(sock, "list-panes", "-s", "-t", f"={HOME_SESSION}", "-F", "#{@tab_group}").split())
    if set(groups) - used:
        groups = {g: v for g, v in groups.items() if g in used}
        save(groups)
    seen = set()
    for _, wid, _, gid, _, _ in wins:
        g = groups.get(gid)
        if not g:
            for opt in ("@group", "@gname", "@gcolor", "@gcollapsed", "@gfirst", "@gcount"):
                setw(sock, wid, opt)
            continue
        setw(sock, wid, "@gname", g.get("name") or "group")
        setw(sock, wid, "@gcolor", g.get("color") or COLORS[0])
        setw(sock, wid, "@gcollapsed", "1" if g.get("collapsed") else None)
        setw(sock, wid, "@gcount", sum(1 for w in wins if w[3] == gid))
        setw(sock, wid, "@gfirst", None if gid in seen else "1")
        seen.add(gid)
    tmux(sock, "refresh-client", "-S")
    for c in out(sock, "list-clients", "-F", "#{client_name}").splitlines():
        tmux(sock, "refresh-client", "-S", "-t", c)


# ---------------------------------------------------------------- split view
LAYOUTS = {"grid": "tiled", "side by side": "even-horizontal", "stacked": "even-vertical",
           "one big + rest": "main-vertical"}


def pane_tag(sock, pane, name, account, group="", order="", named=""):
    """Remember which tab a pane came from, once (so nested views keep the original names and order)."""
    if not out(sock, "display", "-p", "-t", pane, "#{@tab_name}"):
        tmux(sock, "set-option", "-p", "-t", pane, "@tab_name", name)
        tmux(sock, "set-option", "-p", "-t", pane, "@tab_order", f"{int(order or 0):04d}")
        if named:
            tmux(sock, "set-option", "-p", "-t", pane, "@tab_named", "1")
        if account:
            tmux(sock, "set-option", "-p", "-t", pane, "@tab_account", account)
        if group:
            tmux(sock, "set-option", "-p", "-t", pane, "@tab_group", group)


def tag_window(sock, win):
    try:
        name, acct, group, order, named = (out(sock, "display", "-p", "-t", win,
                                               "#{window_name}\t#{@account}\t#{@group}\t#{window_index}\t#{@named}")
                                           .split("\t") + ["", "", "", ""])[:5]
        if not name:
            return False
    except ValueError:
        return False
    for pane in out(sock, "list-panes", "-t", win, "-F", "#{pane_id}").splitlines():
        pane_tag(sock, pane, name, acct, group, order, named)
    return True


def view(sock, srcs, dst, layout=""):
    """Show every tab in srcs inside dst at once (as many as you like), laid out as asked."""
    srcs = [w for w in dict.fromkeys(srcs) if w and w != dst]
    if not srcs or not tag_window(sock, dst):
        return
    for src in srcs:
        if not tag_window(sock, src):
            continue
        for pane in out(sock, "list-panes", "-t", src, "-F", "#{pane_id}").splitlines():
            tmux(sock, "join-pane", "-h", "-d", "-s", pane, "-t", dst)
            tmux(sock, "select-layout", "-t", dst, "tiled")          # make room before the next one joins
    names = out(sock, "list-panes", "-t", dst, "-F", "#{@tab_name}").splitlines()
    if not layout:
        layout = "side by side" if len(names) <= 3 else "grid"
    tmux(sock, "select-layout", "-t", dst, LAYOUTS.get(layout, layout))
    names = list(dict.fromkeys(n for n in names if n))
    title = " + ".join(names) if len(names) <= 3 else f"{names[0]} + {len(names) - 1} more"
    tmux(sock, "rename-window", "-t", dst, title)
    setw(sock, dst, "@split", "1")
    setw(sock, dst, "pane-border-status", "top")                     # each pane shows its tab's name
    sync(sock)


def split(sock, src, dst):
    view(sock, [src], dst)


def unsplit(sock, win):
    fmt = "#{@tab_order}\t#{pane_id}\t#{@tab_name}\t#{@tab_account}\t#{@tab_group}\t#{@tab_named}"
    panes = ["\t".join(r.split("\t")[1:]) for r in sorted(out(sock, "list-panes", "-t", win, "-F", fmt).splitlines())]
    if len(panes) < 2:
        return
    tmux(sock, "resize-pane", "-Z", "-t", win) if out(sock, "display", "-p", "-t", win, "#{window_zoomed_flag}") == "1" else None
    groups = load()
    keep_id, keep_name, keep_acct, keep_group, keep_named = (panes[0].split("\t") + ["", "", "", ""])[:5]
    last = win
    for row in panes[1:]:
        pid, name, acct, group, named = (row.split("\t") + ["", "", "", ""])[:5]
        new = out(sock, "break-pane", "-d", "-s", pid, "-a", "-t", last, "-n", name or "shell", "-P", "-F", "#{window_id}")
        if new:
            setw(sock, new, "@account", acct or None)
            setw(sock, new, "@group", group if group in groups else None)
            setw(sock, new, "@named", named or None)
            for opt in ("@tab_name", "@tab_account", "@tab_group", "@tab_order", "@tab_named"):
                tmux(sock, "set-option", "-pu", "-t", pid, opt)
            last = new
    tmux(sock, "rename-window", "-t", win, keep_name or "shell")
    setw(sock, win, "@account", keep_acct or None)
    setw(sock, win, "@group", keep_group if keep_group in groups else None)
    setw(sock, win, "@named", keep_named or None)
    for opt in ("@tab_name", "@tab_account", "@tab_group", "@tab_order", "@tab_named"):
        tmux(sock, "set-option", "-pu", "-t", keep_id, opt)
    for opt in ("@split", "pane-border-status"):
        setw(sock, win, opt)
    sync(sock)


# ---------------------------------------------------------------- groups and hiding
def new_group(sock, win, name):
    groups = load()
    gid = next(f"g{i}" for i in range(1, 999) if f"g{i}" not in groups)
    used = {g.get("color") for g in groups.values()}
    color = next((c for c in COLORS if c not in used), COLORS[len(groups) % len(COLORS)])
    groups[gid] = {"name": (name or "group").strip()[:24], "color": color, "collapsed": False}
    save(groups)
    join(sock, win, gid)


def join(sock, win, gid):
    groups = load()
    if gid not in groups:
        return
    mine = [w for w in windows(sock) if w[3] == gid and w[1] != win]
    setw(sock, win, "@group", gid)
    if mine:                                                         # land right after the group's last tab
        tmux(sock, "move-window", "-d", "-a", "-s", win, "-t", mine[-1][1])
    sync(sock)


def leave(sock, win):
    groups = load()
    gid = out(sock, "display", "-p", "-t", win, "#{@group}")
    mine = [w for w in windows(sock) if w[3] == gid]
    setw(sock, win, "@group")
    if gid in groups and len(mine) > 1 and mine[-1][1] != win:      # step out to the right of the group
        tmux(sock, "move-window", "-d", "-a", "-s", win, "-t", mine[-1][1])
    sync(sock)


def collapse(sock, gid):
    groups = load()
    if gid in groups:
        groups[gid]["collapsed"] = not groups[gid].get("collapsed")
        save(groups)
    sync(sock)


def rename_group(sock, gid, name):
    groups = load()
    if gid in groups and name.strip():
        groups[gid]["name"] = name.strip()[:24]
        save(groups)
    sync(sock)


def ungroup_all(sock, gid):
    for w in windows(sock):
        if w[3] == gid:
            setw(sock, w[1], "@group")
    sync(sock)


# ---------------------------------------------------------------- menus
def me(sock):
    return f"python3 {shlex.quote(ME)} -S {shlex.quote(sock)}"


def run(sock, *args):
    """A menu command that calls back into tabs.py."""
    return "run-shell -b " + shlex.quote(f"{me(sock)} " + " ".join(shlex.quote(a) for a in args) + " >/dev/null 2>&1")


def current(sock, session):
    return out(sock, "display", "-p", "-t", f"={session}:", "#{window_id}")


def menu(sock, client, session, win=""):
    win = win or current(sock, session)
    name, gid, hidden, panes = (out(sock, "display", "-p", "-t", win,
                                    "#{window_name}\t#{@group}\t#{@hidden}\t#{window_panes}").split("\t") + ["", "", "", "1"])[:4]
    groups = load()
    wins = windows(sock)
    items = []
    add = lambda label, key, cmd: items.extend([label, key, cmd])
    sep = lambda: items.extend(["", "", ""])

    # split view
    if len(wins) > 1:
        add("▦  View many tabs at once…", "v", run(sock, "viewmany", client, session))
        add("▦  View ALL tabs at once", "a", run(sock, "viewall", session))
        add("◫  Split with one tab…", "s", run(sock, "splitmenu", client, session, win))
    if panes.isdigit() and int(panes) > 1:
        for n, (label, lay) in enumerate(LAYOUTS.items()):
            add(f"   Layout: {label}", str(n + 1), f"select-layout -t {win} {lay}")
        add("   Zoom the current pane in / out", "z", f"resize-pane -Z -t {win}")
        add("▭  Back to separate tabs", "u", run(sock, "unsplit", win))
    sep()
    # groups
    add("▣  Add to new group…", "g", run(sock, "newgroup", client, win))
    for i, (g, v) in enumerate(list(groups.items())[:6]):
        if g != gid:
            add(f"   Add to “{v.get('name', 'group')}”", str(i + 1), run(sock, "group", win, g))
    if gid in groups:
        gname = groups[gid].get("name", "group")
        add("   Remove from group", "r", run(sock, "ungroup", win))
        add(f"   {'Expand' if groups[gid].get('collapsed') else 'Collapse'} “{gname}”", "c", run(sock, "collapse", gid))
        add(f"   Rename “{gname}”…", "n",
            f"command-prompt -p 'group name:' -I {shlex.quote(gname)} " +
            shlex.quote(f"run-shell -b \"{me(sock)} groupname {gid} '%%' >/dev/null 2>&1\""))
        add(f"   Ungroup all of “{gname}”", "x", run(sock, "ungroupall", gid))
    sep()
    # hiding
    if hidden == "1":
        add("◉  Show this tab in the bar", "h", run(sock, "unhide", win))
    else:
        add("◌  Hide this tab (keeps running)", "h", run(sock, "hide", win))
    hid = [w for w in wins if w[4] and w[1] != win]
    for w in hid[:6]:
        add(f"   Show hidden: {w[2][:28]}", "", run(sock, "unhide", w[1]) + f" ; select-window -t {w[1]}")
    sep()
    shown = out(sock, "display", "-p", "-t", win, "#{E:@sakura-name}") or name
    add("✎  Rename tab…", "e", f"command-prompt -p 'rename tab:' -I {shlex.quote(shown)} " +
        shlex.quote(f"rename-window -t {win} -- '%%' ; set-option -w -t {win} @named 1"))
    if out(sock, "display", "-p", "-t", win, "#{@named}") == "1":
        add("✦  Use automatic name (Claude's chat title)", "", f"set-option -wu -t {win} @named")
    add("×  Close tab…", "", f"confirm-before -p {shlex.quote(f'close tab {name[:30]}? (y/n)')} " +
        shlex.quote(f"kill-window -t {win}"))
    while items and items[-3:] == ["", "", ""]:
        items = items[:-3]
    title = f"#[align=centre] {(out(sock, 'display', '-p', '-t', win, '#{E:@sakura-name}') or name)[:34]} "
    tmux(sock, "display-menu", "-c", client, "-x", "M", "-y", "S", "-T", title, *items)


def split_menu(sock, client, session, win=""):
    win = win or current(sock, session)
    items = []
    for i, w in enumerate(x for x in windows(sock) if x[1] != win):
        if i >= 9:
            break
        items += [f"{w[2][:34]}{'  (hidden)' if w[4] else ''}", str(i + 1), run(sock, "split", w[1], win)]
    if items:
        tmux(sock, "display-menu", "-c", client, "-x", "M", "-y", "S", "-T", "#[align=centre] show beside this tab ", *items)


def picker(sock, session):
    """A popup: tick any tabs (or all), pick a layout, and see them all at once."""
    sys.path.insert(0, os.path.dirname(ME))
    from panel import Panel, PINK, MINT, LILAC, GOLD, SKY, INK, DIM, FAINT, button
    here = current(sock, session)
    st = {"picked": {here} if here else set(), "layout": "auto", "top": 0}
    names = list(LAYOUTS) + ["auto"]

    def build(p, W, H):
        wins = windows(sock)
        p.line((" Show tabs together ", PINK), ("  tick as many as you like, then show them", FAINT))
        p.rule(W)
        p.line((" ", INK), button("all", MINT, "all"), (" ", INK), button("none", DIM, "none"),
               ("   ", INK), *[s for n in names for s in (button(("● " if st["layout"] == n else "○ ") + n,
                                                                  GOLD if st["layout"] == n else DIM, "L:" + n), (" ", INK))])
        p.rule(W)
        rows = H - 8
        for w in wins[st["top"]:st["top"] + rows]:
            on = w[1] in st["picked"]
            extra = ("  hidden" if w[4] else "") + (f"  ({w[5]} panes)" if w[5] > 1 else "")
            p.line((" ", INK), (("[x] " if on else "[ ] ") + f"{w[0]:>2}  {w[2][:W - 24]}", MINT if on else INK, "T:" + w[1]),
                   (extra, FAINT))
        while len(p.rows) < H - 2:
            p.line()
        n = len(st["picked"])
        p.line((" ", INK), button(f"show {n} at once" if n > 1 else "pick at least 2", PINK if n > 1 else FAINT, "go"),
               (" ", INK), button("back to separate tabs", SKY, "undo"), (" ", INK), button("cancel", DIM, "close"),
               ("   space/click ticks · a = all · enter shows", FAINT))

    def act(a):
        wins = windows(sock)
        if a == "all":
            st["picked"] = {w[1] for w in wins}
        elif a == "none":
            st["picked"] = set()
        elif a.startswith("L:"):
            st["layout"] = a[2:]
        elif a.startswith("T:"):
            st["picked"] ^= {a[2:]}
        elif a == "undo":
            unsplit(sock, here)
            return "close"
        elif a == "close":
            return "close"
        elif a == "go" and len(st["picked"]) > 1:
            order = [w[1] for w in wins if w[1] in st["picked"]]
            dst = here if here in st["picked"] else order[0]
            view(sock, [w for w in order if w != dst], dst, "" if st["layout"] == "auto" else st["layout"])
            tmux(sock, "select-window", "-t", dst)
            return "close"

    def key(ch):
        if ch in ("\r", "\n"):
            return act("go")
        if ch == "a":
            return act("all")
        if ch == "up":
            st["top"] = max(0, st["top"] - 1)
        if ch == "down":
            st["top"] += 1

    Panel().run(build, act, key, fps=4, quit_keys=(b"\x1b", b"\x03", b"q"))


def open_picker(sock, client, session):
    size = out(sock, "display", "-p", "-c", client, "#{client_width} #{client_height}").split()
    w, h = (min(96, int(size[0])), min(30, int(size[1]))) if len(size) == 2 and all(x.isdigit() for x in size) else (96, 30)
    tmux(sock, "display-popup", "-c", client, "-E", "-w", str(w), "-h", str(h), "-b", "rounded", "-S", "fg=#96c4f0",
         "-T", " ▦ view many ", f"{me(sock)} picker {shlex.quote(session)}")


def new_group_prompt(sock, client, win):
    tmux(sock, "command-prompt", "-t", client, "-p", "new group name:",
         f"run-shell -b \"{me(sock)} groupnew {win} '%%' >/dev/null 2>&1\"")


def main(argv):
    sock = ""
    if len(argv) >= 2 and argv[0] == "-S":
        sock, argv = argv[1], argv[2:]
    if not sock or not argv:
        print(__doc__.strip())
        return 0
    cmd, a = argv[0], argv[1:]
    if cmd == "menu" and len(a) >= 2:
        menu(sock, a[0], a[1], a[2] if len(a) > 2 else "")
    elif cmd == "splitmenu" and len(a) >= 2:
        split_menu(sock, a[0], a[1], a[2] if len(a) > 2 else "")
    elif cmd == "picker" and a:
        picker(sock, a[0])
    elif cmd == "viewmany" and len(a) >= 2:
        open_picker(sock, a[0], a[1])
    elif cmd == "viewall" and a:
        here = current(sock, a[0])
        view(sock, [w[1] for w in windows(sock) if w[1] != here], here, "grid")
    elif cmd == "split" and len(a) == 2:
        split(sock, a[0], a[1])
    elif cmd == "unsplit" and a:
        unsplit(sock, a[0])
    elif cmd == "newgroup" and len(a) == 2:
        new_group_prompt(sock, a[0], a[1])
    elif cmd == "groupnew" and len(a) == 2:
        new_group(sock, a[0], a[1])
    elif cmd == "group" and len(a) == 2:
        join(sock, a[0], a[1])
    elif cmd == "ungroup" and a:
        leave(sock, a[0])
    elif cmd == "ungroupall" and a:
        ungroup_all(sock, a[0])
    elif cmd == "groupname" and len(a) == 2:
        rename_group(sock, a[0], a[1])
    elif cmd == "collapse" and a:
        collapse(sock, a[0])
    elif cmd in ("hide", "unhide") and a:
        setw(sock, a[0], "@hidden", "1" if cmd == "hide" else None)
        sync(sock)
    elif cmd == "sync":
        sync(sock)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception:                                                # a tab click must never crash loudly
        sys.exit(0)
