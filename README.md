<p align="center"><img src="docs/icon.png" width="160" alt="sakura-desk icon: a torii under a moon"></p>

# sakura-desk

A living cherry-blossom scene for your Mac's Terminal, with your shell floating in a torii.

Open a Terminal window and you get a pixel-art world that fills it: a bonsai in bloom, petals on the
wind, Fuji over a lake, clouds drifting, the light following the time of day. Your shell sits in the
middle of it, framed by a red torii, with tabs and buttons along the bottom. Hide it and the whole
window is the scene. Walk away for a while and the window goes quiet: a night screen with a big
clock, what each tab is doing, and the art.

Everything runs in the Terminal app you already have. There's no Electron and nothing in the
background except tmux and a small Python program per window.

## What you get

- **The scene.** Pixel art drawn in half-blocks: a bonsai that grows in, falling petals you can scatter
  with a click or blow with the scroll wheel, drifting clouds, a lake with a fisherman, dawn, day,
  dusk and night.
- **Your shell in a torii.** A floating box with tabs and buttons. Click the 桜 seal on the frame (or
  press ctrl-]) to hide it; press ctrl-] or start typing to bring it back. Tabs keep running when
  the window closes.
- **Dormant mode.** After 10 minutes without typing or clicking (you choose), the shell fades out and a
  night screen takes over: a clock, your tabs (working, idle, needs you) and the art. Any key brings
  you back.
- **An intro** (optional): your name assembles out of flying characters, then a sakura wipe opens the
  desk.
- **Everything in one settings file**, with add-ons you can switch on.

## Install

You need macOS, the Terminal app, and [Homebrew](https://brew.sh) (the installer uses it to get tmux
and Python if you don't have them).

```sh
curl -fsSL https://raw.githubusercontent.com/{{OWNER}}/sakura-desk/main/install.sh | sh
```

Or from a clone:

```sh
git clone https://github.com/{{OWNER}}/sakura-desk.git
cd sakura-desk && ./install.sh
```

The installer asks before it changes anything. It puts the desk in `~/.local/share/sakura`, adds the
`sakura-desk` command, writes your settings file, adds a short marked block to `~/.zshrc` so new
Terminal windows open the desk, and builds **Sakura.app** in `~/Applications`. Drag Sakura.app to your
Dock: clicking it opens a new desk window. (The first time, macOS asks to let Sakura control Terminal.
That's how it opens the window.)

Open a new Terminal window and you're in.

## Using it

| Do this | And this happens |
|---|---|
| ctrl-] | Hide the shell, or bring it back |
| Click the 桜 seal | Hide the shell |
| Start typing on the scene | The shell comes back with what you typed |
| Click the scene | Petals burst from where you clicked |
| Scroll on the scene | Wind |
| Space / ↑ / ← → (shell hidden) | A gust of petals / a new tree / change the light |
| ctrl-q (shell hidden) | Drop to a plain shell in this window, no tmux |
| [ + claude ] [ + shell ] | New tabs; [ ✎ rename ] and [ × close ] act on the current tab |

Commands:

```
sakura-desk settings       open your settings file
sakura-desk reload         apply changed settings to open windows
sakura-desk dormant now    go dormant right away (dormant on | off | MINUTES)
sakura-desk intro on       play the intro in every new window (off to stop)
sakura-desk tabs           reach your running tabs from any terminal
sakura-desk off | on       stop or start opening the desk in new windows
sakura-desk status         is it on, and does it pass its health check?
```

If anything ever goes wrong, the desk steps aside: a broken install, a missing tool or a failed
health check gives you a normal shell instead.

## Settings

Everything lives in `~/.config/sakura/settings.toml`, a commented file. Run `sakura-desk settings` to
open it, change what you like, then `sakura-desk reload`. A value that doesn't make sense falls back to
its default, so you can't break the desk by editing it.

| Setting | Default | What it does |
|---|---|---|
| `you.name` | `""` | Your name, for the intro and the greeting. Empty: your macOS name. |
| `desk.box_width` | `0.62` | How much of the window the shell box takes, from 0.4 to 0.9. |
| `desk.time_of_day` | `"auto"` | The light: auto (follows the clock), dawn, day, dusk or night. |
| `desk.fps` | `12` | Scene frames per second while you work. Lower uses less battery. |
| `desk.hide_key` | `"C-]"` | The key that hides and shows the shell, as tmux names it (C-] is ctrl-]). |
| `intro.enabled` | `false` | Play the name intro on every new desk window. |
| `dormant.enabled` | `true` | Go dormant (clock, stats and art) when a window is left alone. |
| `dormant.minutes` | `10` | Minutes without typing or clicking before a window goes dormant. |
| `colors.frame` | `"#c83e2e"` | The torii frame's lacquer. |
| `colors.seal` | `"#78161c"` | The seal on the sill. Click it to hide the shell. |
| `colors.bar` | `"#241a20"` | The shell's tab and button bar. |
| `addons.accounts` | `false` | Claude accounts via clausona: pick an account per tab, usage on each tab, an accounts button. |
| `addons.vpn` | `false` | A Proton VPN button on the bar (needs the Proton VPN app). |
| `addons.fisherman` | `false` | Click the fisherman for a habit log; checking things off unlocks things in the lake. |
| `addons.player` | `false` | `sakura-desk play`: a tiny floating video player (needs mpv). |
| `fisherman.tasks` | `["Gym", "Study", "Sleep 7h+", "Water"]` | The habits in the fisherman's log. |

## Add-ons

Off by default, on with one line in your settings:

- **accounts**: if you run several Claude Code accounts with [clausona](https://github.com/larcane97/clausona),
  [ + claude ] asks which account to use, each tab shows that account's usage, and the night screen
  shows every account's 5-hour and weekly usage. Without it, [ + claude ] just opens `claude`.
- **vpn**: a button that switches Proton VPN on and off and shows whether you're protected. Needs the
  Proton VPN app, signed in, with Auto-connect on.
- **fisherman**: click the fisherman in his boat for a log of daily habits. Checking things off earns
  coins and streaks that unlock things in the lake: lily pads, a stone lantern, koi, a torii,
  fireflies.
- **player**: `sakura-desk play '<youtube link or search words>'` opens a tiny floating player docked
  over the scene (needs mpv).

## Uninstall

```sh
./uninstall.sh            # keeps your settings
./uninstall.sh --purge    # removes them too
```

It removes the desk, its commands, Sakura.app and the marked block in `~/.zshrc`. It never closes
your open tabs unless you add `--stop` or say yes when it asks.

## How it works

Each desk window runs two tmux servers. One (`sakura`) holds the scene: a Python program that
paints the window every frame, sending only the cells that changed. The other (`sakura-shell`) holds
your tabs, shown in a borderless popup inside the torii, so hiding the shell never stops anything.
The frame is painted by the scene; the shell's own bottom row repaints the sill so its 桜 seal can be
clicked (tmux ignores clicks outside an open popup). Settings that tmux draws itself, like the
buttons and colours, are written into small tmux snippets by `config.py`.

## Development

```sh
./install.sh --dev        # link the desk to your clone, so edits are live
python3 -m unittest       # the tests (isolated: they never touch your desk or settings)
```

## License

MIT. See [LICENSE](LICENSE).
