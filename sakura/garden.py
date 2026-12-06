#!/usr/bin/env python3
"""sakura garden: the bonsai is one tree that lives on, and grows with what you actually do.

    sakura-desk garden          how it's doing: age, size, bloom, the last week's activity
    garden.py update            re-count activity now (the scene does this in the background)

Every day counts the commits you made in your projects, the Claude sessions you ran and the
fisherman's-log tasks you ticked. Active days make it grow, from 75% of its full size to all of it
over about a month of them; it never shrinks. A few days away and the blossoms thin out; they come
back as soon as you do. It's the same tree in every window: its seed lives in
~/.config/sakura/garden.json (↑ in the scene replants a different tree, and the growth carries over).
"""
import datetime, json, os, random, subprocess, sys, time

HERE = os.path.dirname(os.path.realpath(__file__))
PATH = os.environ.get("SAKURA_GARDEN") or os.path.expanduser("~/.config/sakura/garden.json")
# Personal bits, in one place (the open-source desk reads these from settings instead).
EXTRA_REPOS = (os.path.expanduser("~/video-project"), os.path.expanduser("~/Organized/Projects/sakura-desk"))
CLAUDE_DIRS = [os.path.join(os.path.expanduser("~"), d, "projects") for d in (".claude", ".claude-euphoria")]
ROLLOVER = 4                                    # a day runs 4am to 4am, like the fisherman's log
START, FULL_DAYS, ACTIVE, LOOKBACK = 0.75, 30, 3, 7
EVERY = 20 * 60                                 # re-count at most this often


def day_of(t):
    return (datetime.datetime.fromtimestamp(t) - datetime.timedelta(hours=ROLLOVER)).date()


def today():
    return day_of(time.time())


def load():
    try:
        with open(PATH) as fh:
            d = json.load(fh)
        if isinstance(d, dict) and isinstance(d.get("seed"), float) and isinstance(d.get("days"), dict):
            return d
    except (OSError, ValueError, TypeError):
        pass
    return None


def save(d):
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    tmp = f"{PATH}.{os.getpid()}.tmp"
    with open(tmp, "w") as fh:
        json.dump(d, fh, indent=1, sort_keys=True)
    os.replace(tmp, PATH)


def points(v):
    return min(v.get("commits", 0), 8) + min(v.get("claude", 0), 8) + 2 * min(v.get("tasks", 0), 5)


def growth(d, on=None):
    """{size 0.75..1, bloom 0.35..1, active days, days since the last one} for a garden."""
    on = on or today()
    active = sorted(k for k, v in d["days"].items() if points(v) >= ACTIVE and k <= on.isoformat())
    last = datetime.date.fromisoformat(active[-1] if active else d.get("planted", on.isoformat()))
    idle = max(0, (on - last).days)
    return {"size": round(START + (1 - START) * min(1.0, len(active) / FULL_DAYS), 3),
            "bloom": 1.0 if idle <= 1 else round(max(0.35, 1 - 0.13 * (idle - 1)), 2),
            "active": len(active), "idle": idle}


# ---- counting what you did -------------------------------------------------------------------------
def author():
    for cmd in (["git", "config", "--global", "user.name"], ["id", "-F"]):
        try:
            name = subprocess.run(cmd, capture_output=True, text=True, timeout=5).stdout.strip()
            if name:
                return name
        except (OSError, subprocess.SubprocessError):
            pass
    return ""


def repos():
    found = list(EXTRA_REPOS)
    try:
        sys.path.insert(0, HERE)
        import projects
        found += [p[2] for p in projects.projects()]
    except Exception:
        pass
    seen, out = set(), []
    for r in found:
        real = os.path.realpath(r)
        if real not in seen and os.path.exists(os.path.join(real, ".git")):
            seen.add(real)
            out.append(real)
    return out


def count(since):
    """{day: {commits, claude, tasks}} for every day from `since` (a date) to today."""
    days = {}

    def add(day, k, n=1):
        if day >= since:
            v = days.setdefault(day.isoformat(), {"commits": 0, "claude": 0, "tasks": 0})
            v[k] += n
    start = datetime.datetime.combine(since, datetime.time(ROLLOVER)).isoformat()
    who, hashes = author(), set()
    for repo in repos():
        try:
            out = subprocess.run(["git", "-C", repo, "log", "--all", f"--since={start}", f"--author={who}",
                                  "--format=%H %ct"], capture_output=True, text=True, timeout=20).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        for line in out.splitlines():
            h, _, t = line.partition(" ")
            if t.isdigit() and h not in hashes:                     # a commit in two clones counts once
                hashes.add(h)
                add(day_of(int(t)), "commits")
    floor = time.mktime(since.timetuple())
    for base in CLAUDE_DIRS:                                        # Claude sessions, by when they last ran
        try:
            folders = list(os.scandir(base))
        except OSError:
            continue
        for f in folders:
            try:
                for e in os.scandir(f.path):
                    if e.name.endswith(".jsonl"):
                        t = e.stat().st_mtime
                        if t >= floor:
                            add(day_of(t), "claude")
            except OSError:
                pass
    try:
        sys.path.insert(0, HERE)
        import tracker
        for k, ids in tracker.load().get("days", {}).items():
            add(datetime.date.fromisoformat(k), "tasks", len(ids))
    except Exception:
        pass
    return days


def update(force=False):
    """Plant the garden if there isn't one, then re-count the last couple of days."""
    d = load()
    if d and not force and time.time() - d.get("counted_at", 0) < EVERY:
        return d
    lock = PATH + ".lock"
    try:
        if time.time() - os.stat(lock).st_mtime < 5 * 60:
            return d
    except OSError:
        pass
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    open(lock, "w").close()
    try:
        t = today()
        if d is None or not d.get("counted_at"):                    # first count: the last week too
            d = d or {"seed": random.random(), "planted": t.isoformat(), "days": {}}
            since = t - datetime.timedelta(days=LOOKBACK)
        else:
            since = t - datetime.timedelta(days=2)                  # late commits, sessions that ran past 4am
        fresh = count(since)
        for k in list(d["days"]):
            if k >= since.isoformat():
                del d["days"][k]
        d["days"].update(fresh)
        d["counted_at"] = time.time()
        cur = load()                                                # keep a replant that happened meanwhile
        if cur and cur.get("seed") != d["seed"] and cur.get("replanted_at", 0) > d.get("replanted_at", 0):
            d["seed"], d["replanted_at"] = cur["seed"], cur["replanted_at"]
        save(d)
        return d
    finally:
        try:
            os.remove(lock)
        except OSError:
            pass


def update_soon():
    """The scene calls this now and then: a background re-count, if one is due."""
    d = load()
    if d and time.time() - d.get("counted_at", 0) < EVERY:
        return
    subprocess.Popen([sys.executable, os.path.realpath(__file__), "update"], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def state():
    """For the scene, fast (no counting): (seed, size, bloom), or None before the garden is planted."""
    d = load()
    if not d:
        return None
    g = growth(d)
    return d["seed"], g["size"], g["bloom"]


def plant(seed):
    """Plant the garden with this tree (the scene's first one), if there isn't one yet. Instant: the
    counting happens later, in the background."""
    if load() is None:
        save({"seed": float(seed), "planted": today().isoformat(), "days": {}, "counted_at": 0})


def thinned(cells, seed, bloom, wood):
    """The blossom pixels a thinning tree has lost: (1 - bloom) of them, in clumps (value noise on a
    9 x 6 pixel lattice), the same clumps every time for the same tree."""
    px = [(x, 2 * y + k) for x, y, a, b in cells for k, p in ((0, a), (1, b)) if p and p[1] != wood]
    r, lat = random.Random(seed), {}

    def corner(i, j):
        if (i, j) not in lat:
            lat[(i, j)] = r.random()
        return lat[(i, j)]

    def noise(X, Y):
        fx, fy = X / 9, Y / 6
        i, j = int(fx // 1), int(fy // 1)
        u, v = fx - i, fy - j
        top = corner(i, j) + (corner(i + 1, j) - corner(i, j)) * u
        bot = corner(i, j + 1) + (corner(i + 1, j + 1) - corner(i, j + 1)) * u
        return top + (bot - top) * v + r.uniform(-0.06, 0.06)

    ranked = sorted(px, key=lambda q: noise(*q))
    return set(ranked[:round(len(ranked) * (1 - bloom))])


def replant(seed):
    d = load()
    if d:
        d["seed"], d["replanted_at"] = float(seed), time.time()
        save(d)


class SceneGarden:
    """Mixed into scene.Scene: the garden's say over the tree. The scene only ever reads
    garden.json (fast); counting runs here, in the background. Nothing in here may take the scene
    down: any trouble and the tree is simply full-size and in full bloom, as before."""
    garden, garden_checked, dropped = None, -1e9, frozenset()

    def plant_garden(self):
        try:
            if state() is None:                                     # first ever tree: plant it
                plant(self.rng.random())
            self.garden = state()
        except Exception:
            self.garden = None

    def garden_seed(self):
        return self.garden[0] if self.garden else None

    def replant_garden(self, seed):
        try:
            if self.garden:
                replant(seed)
                self.garden = (seed,) + tuple(self.garden[1:])
        except Exception:
            pass

    def grow_to_garden(self, fresh=False):
        """A younger tree is smaller, standing where the full-grown one would (bx stays put)."""
        if fresh:
            self.TW_full, self.TH_full = self.TW, self.TH
        size = self.garden[1] if self.garden else 1.0
        self.TW, self.TH = max(12, round(self.TW_full * size)), max(6, round(self.TH_full * size))

    def tree_box(self):
        """(full width, full height, size): the tree is designed full-size, then drawn at `size`,
        so it's the same tree at every age."""
        return getattr(self, "TW_full", self.TW), getattr(self, "TH_full", self.TH), (self.garden[1] if self.garden else 1.0)

    def thin_tree(self):
        """The tree's cells, less the blossoms a few days away have cost it (bloom 0.35 .. 1)."""
        self.dropped, cells = frozenset(), self.tree.cells
        try:
            if self.garden and self.garden[2] < 1:
                from bonsai import WOOD
                gone = self.dropped = frozenset(thinned(cells, self.tree_seed, self.garden[2], WOOD))
                cells = [(x, y, None if (x, 2 * y) in gone else a, None if (x, 2 * y + 1) in gone else b)
                         for x, y, a, b in cells]
        except Exception:
            pass
        self.tree_cells = cells

    def refresh_garden(self, now):
        """Once a minute: has the garden grown, thinned, or been replanted in another window?"""
        if now - self.garden_checked < 60:
            return
        self.garden_checked = now
        try:
            update_soon()
            g, old = state(), self.garden
        except Exception:
            return
        if g is None or g == old:
            return
        self.garden = g
        if old is None or g[1] != old[1] or g[0] != self.tree_seed:
            self.grow_to_garden()
            self.new_tree(False, g[0], replant=False)
        else:
            self.thin_tree()
            self.color_tree()


def report():
    d = update()
    if not d:
        print("the garden isn't planted yet")
        return 1
    g, t = growth(d), today()
    planted = datetime.date.fromisoformat(d["planted"])
    age = (t - planted).days + 1
    print(f"🌸 your bonsai · planted {planted.strftime('%b %-d')} (day {age})")
    size, bloom, active, idle = round(g["size"] * 100), round(g["bloom"] * 100), g["active"], g["idle"]
    print(f"   size   {size}% of full · {active} active day{'s' * (active != 1)}"
          + ("" if size >= 100 else f" (full at {FULL_DAYS})"))
    print("   bloom  " + ("full" if bloom >= 100 else f"{bloom}%, thinning")
          + ("" if idle <= 1 else f" · {idle} days since you were last active"))
    print("   last week:")
    for i in range(6, -1, -1):
        day = t - datetime.timedelta(days=i)
        v = d["days"].get(day.isoformat(), {})
        p = points(v)
        mark = "●" if p >= ACTIVE else "·"
        print(f"     {mark} {day.strftime('%a %b %-d'):<11} {v.get('commits', 0):>3} commits  "
              f"{v.get('claude', 0):>3} claude sessions  {v.get('tasks', 0):>2} log tasks")
    return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["update"]:
        update(force=True)
    elif not a or a[:1] == ["status"]:
        sys.exit(report())
    else:
        print(__doc__.strip())
