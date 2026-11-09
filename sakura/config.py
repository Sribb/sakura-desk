#!/usr/bin/env python3
"""sakura-desk settings: one commented file, ~/.config/sakura/settings.toml, read by every part
of the desk. Change it in any editor, or with the arrow keys in `sakura-desk settings`.

    config.py get KEY            e.g. `config.py get dormant.minutes`
    config.py set KEY VALUE      e.g. `config.py set colors.frame "#3a6ea5"`
    config.py show               every setting and its value
    config.py path               where the settings file is
    config.py init               write the commented settings file if there isn't one
    config.py tmux               write the tmux snippets the settings drive (buttons, colours, keys)

A bad value never breaks the desk: anything that doesn't parse or is out of range falls back to
its default. Override the file with SAKURA_SETTINGS and the snippet folder with SAKURA_STATE.
"""
import json, os, re, sys, tomllib

PATH = os.environ.get("SAKURA_SETTINGS") or os.path.expanduser("~/.config/sakura/settings.toml")
STATE = os.environ.get("SAKURA_STATE") or os.path.expanduser("~/.cache/sakura")
HOME = "~/.local/share/sakura"                                  # where the desk is installed

# (section, key, default, help). The help text becomes the file's comments and the settings screen.
SCHEMA = [
    ("you", "name", "", "Your name, for the intro and the greeting. Empty: your macOS name."),
    ("desk", "box_width", 0.62, "How much of the window the shell box takes, from 0.4 to 0.9."),
    ("desk", "time_of_day", "auto", "The light: auto (follows the clock), dawn, day, dusk or night."),
    ("desk", "fps", 12, "Scene frames per second while you work. Lower uses less battery."),
    ("desk", "hide_key", "C-]", "The key that hides and shows the shell, as tmux names it (C-] is ctrl-])."),
    ("intro", "enabled", False, "Play the name intro on every new desk window."),
    ("dormant", "enabled", True, "Go dormant (clock, stats and art) when a window is left alone."),
    ("dormant", "minutes", 10, "Minutes without typing or clicking before a window goes dormant."),
    ("colors", "frame", "#c83e2e", "The torii frame's lacquer."),
    ("colors", "seal", "#78161c", "The seal on the sill. Click it to hide the shell."),
    ("colors", "bar", "#241a20", "The shell's tab and button bar."),
    ("addons", "accounts", False, "Claude accounts via clausona: pick an account per tab, usage on each tab, an accounts button."),
    ("addons", "vpn", False, "A Proton VPN button on the bar (needs the Proton VPN app)."),
    ("addons", "fisherman", False, "Click the fisherman for a habit log; checking things off unlocks things in the lake."),
    ("addons", "player", False, "The `play` command: a tiny floating music player (needs mpv)."),
    ("fisherman", "tasks", ["Gym", "Study", "Sleep 7h+", "Water"], "The habits in the fisherman's log."),
]
DEFAULTS = {}
for _s, _k, _v, _ in SCHEMA:
    DEFAULTS.setdefault(_s, {})[_k] = _v
CHOICES = {("desk", "time_of_day"): ("auto", "dawn", "day", "dusk", "night")}
RANGES = {("desk", "box_width"): (0.4, 0.9), ("desk", "fps"): (2, 30), ("dormant", "minutes"): (1, 1440)}
KEY = re.compile(r"^(?:[CMS]-)*(?:[!-~]|F[1-9][0-2]?|Space|Tab|Escape|Enter|BSpace|Home|End|PPage|NPage)$")
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")

_cache = {"mtime": None, "values": None}


def clean(section, key, value):
    """The value if it's valid for this setting, else the default."""
    default = DEFAULTS[section][key]
    try:
        if isinstance(default, bool):
            v = value if isinstance(value, bool) else str(value).strip().lower() in ("1", "true", "yes", "on")
        elif isinstance(default, (int, float)):
            v = type(default)(float(value))
            lo, hi = RANGES.get((section, key), (v, v))
            v = min(max(v, lo), hi)
        elif isinstance(default, list):
            v = [str(x).strip() for x in (value if isinstance(value, list) else str(value).split(",")) if str(x).strip()]
            v = v or list(default)
        else:
            v = str(value).strip()
        if (section, key) in CHOICES and v not in CHOICES[(section, key)]:
            return default
        if section == "colors" and not HEX.match(v):
            return default
        if key == "hide_key" and not KEY.match(v):
            return default
        return v
    except (TypeError, ValueError):
        return default


def load():
    """Every setting, {section: {key: value}}, from the file over the defaults (re-read when it changes)."""
    try:
        mtime = os.stat(PATH).st_mtime_ns
    except OSError:
        mtime = 0
    if _cache["mtime"] == mtime and _cache["values"] is not None:
        return _cache["values"]
    raw = {}
    if mtime:
        try:
            with open(PATH, "rb") as fh:
                raw = tomllib.load(fh)
        except (OSError, tomllib.TOMLDecodeError):
            raw = {}
    values = {s: dict(keys) for s, keys in DEFAULTS.items()}
    for s, keys in DEFAULTS.items():
        given = raw.get(s) if isinstance(raw.get(s), dict) else {}
        for k in keys:
            if k in given:
                values[s][k] = clean(s, k, given[k])
    _cache.update(mtime=mtime, values=values)
    return values


def get(dotted, default=None):
    s, _, k = dotted.partition(".")
    return load().get(s, {}).get(k, default)


def addon(name):
    return bool(get(f"addons.{name}", False))


def name():
    """Your name: the setting, else the macOS full name, else the login name."""
    n = get("you.name") or ""
    if not n:
        try:
            import pwd
            n = pwd.getpwuid(os.getuid()).pw_gecos.split(",")[0].strip() or pwd.getpwuid(os.getuid()).pw_name
        except (KeyError, ImportError):
            n = os.environ.get("USER", "")
    return n


def rgb(hexcolor):
    h = hexcolor.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def hexc(c):
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(v))) for v in c)


def shade(c, k):
    return tuple(max(0, min(255, round(v * k))) for v in c)


def toml_value(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, list):
        return "[" + ", ".join(json.dumps(str(x), ensure_ascii=False) for x in v) + "]"
    return json.dumps(str(v), ensure_ascii=False)


def plain(v):
    """A value as shell scripts want it: true/false, a number, a,comma,list, or the bare string."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, list):
        return ",".join(v)
    return str(v)


def render(values):
    """The settings file: every setting with its help as a comment, in schema order."""
    out = ["# sakura-desk settings. Change anything here, or use the arrow keys in `sakura-desk settings`.",
           "# New desk windows pick changes up; for open ones run `sakura-desk reload`.",
           "# A value that doesn't make sense falls back to its default, so you can't break the desk.", ""]
    section = None
    for s, k, _, help_ in SCHEMA:
        if s != section:
            if section is not None:
                out.append("")
            out.append(f"[{s}]")
            section = s
        out.append(f"# {help_}")
        out.append(f"{k} = {toml_value(values[s][k])}")
    return "\n".join(out) + "\n"


def write(values):
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    tmp = PATH + ".tmp"
    with open(tmp, "w") as fh:
        fh.write(render(values))
    os.replace(tmp, PATH)
    _cache["mtime"] = None


def set_value(dotted, value):
    s, _, k = dotted.partition(".")
    if s not in DEFAULTS or k not in DEFAULTS[s]:
        raise KeyError(dotted)
    values = {sec: dict(keys) for sec, keys in load().items()}
    if isinstance(value, str) and isinstance(DEFAULTS[s][k], list):
        value = [x for x in value.split(",")]
    values[s][k] = clean(s, k, value)
    write(values)
    return values[s][k]


# ---- tmux: the parts of the desk tmux draws itself ----------------------------------------------
def tmux_inner(v=None):
    """The shell's bar (only the buttons for add-ons that are on), its colours, and the hide key."""
    v = v or load()
    bar = rgb(v["colors"]["bar"])
    frame = rgb(v["colors"]["frame"])
    sill, seal, key = hexc(shade(frame, 0.86)), v["colors"]["seal"], v["desk"]["hide_key"]
    b, dark = hexc(bar), hexc(shade(bar, 0.78))
    badge = f' #(python3 {HOME}/bar.py tab "#{{@account}}")' if v["addons"]["accounts"] else ""
    tab = ("#{?window_active,#[bg=#4a2f3d#,fg=#ffe3ee#,bold],#[bg=" + b + "#,fg=#cdb8c2#,nobold]} "
           "#[fg=#8f7f88]#{window_index} #{?window_active,#[fg=#ffe3ee],#[fg=#cdb8c2]}"
           "#{?window_silence_flag,#[fg=#ffd27f]✓ ,}#{?window_bell_flag,#[fg=#ff9db8]● ,}#{window_name}"
           + badge + " #[bg=" + b + "#,nobold]#[norange]")
    buttons = [("new", "#f4b6cc", "[ + claude ]"), ("shell", "#a8d8c8", "[ + shell ]")]
    if v["addons"]["accounts"]:
        buttons.append(("accounts", "#c8b6ff", "[ ⇄ accounts ]"))
    row = f"#[bg={dark}] " + " ".join(f"#[range=user|{r}]#[fg={c}]{t}#[norange]" for r, c, t in buttons)
    if v["addons"]["vpn"]:
        row += f" #[range=user|vpn]#(python3 {HOME}/vpn.py badge)#[norange]"
    row += (" #[range=user|rename]#[fg=#9a8a94][ ✎ rename ]#[norange]"
            " #[range=user|close]#[fg=#9a8a94][ × close ]#[norange]")
    lines = [
        "# generated by config.py from settings.toml: don't edit, change the settings and run `sakura-desk reload`",
        f"set -g status-style 'bg={b},fg=#cdb8c2'",
        "set -g @sakura-tab '" + tab + "'",
        "set -g status-format[1] '" + row + "'",
        f"set -g status-format[2] '#[fill={sill} bg={sill} fg=#e8c074]━#[align=right]#[range=user|hide]"
        f"#[bg={seal} fg=#ffeee0] 桜 #[norange bg={sill} fg=#e8c074]  ━'",
    ]
    if key != "C-]":
        lines += ["unbind -n C-]",
                  f"bind -n {key} run-shell -b \"sh {HOME}/desk.sh hide '#{{session_name}}' '#{{client_name}}' "
                  ">/dev/null 2>&1 || tmux -L sakura-shell detach-client -t '#{client_name}'\""]
    return "\n".join(lines) + "\n"


def tmux_outer(v=None):
    """The key that brings the shell back, when it isn't ctrl-]."""
    v = v or load()
    key = v["desk"]["hide_key"]
    lines = ["# generated by config.py from settings.toml: don't edit, change the settings and run `sakura-desk reload`"]
    if key != "C-]":
        lines += ["unbind -n C-]",
                  f"bind -n {key} run-shell -b \"sh {HOME}/desk.sh popup '#{{client_name}}' >/dev/null 2>&1 || true\""]
    return "\n".join(lines) + "\n"


def write_tmux():
    os.makedirs(STATE, exist_ok=True)
    paths = []
    for which, text in (("inner", tmux_inner()), ("outer", tmux_outer())):
        p = os.path.join(STATE, f"settings-{which}.conf")
        with open(p + ".tmp", "w") as fh:
            fh.write(text)
        os.replace(p + ".tmp", p)
        paths.append(p)
    return paths


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    cmd, rest = argv[0], argv[1:]
    if cmd == "get" and rest:
        v = get(rest[0])
        if v is None:
            print(f"no setting called {rest[0]}", file=sys.stderr)
            return 1
        print(plain(v))
        return 0
    if cmd == "set" and len(rest) == 2:
        try:
            v = set_value(rest[0], rest[1])
        except KeyError:
            print(f"no setting called {rest[0]}", file=sys.stderr)
            return 1
        print(f"{rest[0]} = {toml_value(v)}")
        return 0
    if cmd == "show":
        v = load()
        for s, k, _, _ in SCHEMA:
            print(f"{s}.{k} = {toml_value(v[s][k])}")
        return 0
    if cmd == "path":
        print(PATH)
        return 0
    if cmd == "init":
        if not os.path.exists(PATH):
            write(load())
        print(PATH)
        return 0
    if cmd == "tmux":
        print("\n".join(write_tmux()))
        return 0
    print(__doc__.strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
