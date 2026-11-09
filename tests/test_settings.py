"""Settings: the file, validation, the tmux snippets they drive, and what each part of the desk does
with them. Isolated: a temp settings file and state folder, never yours. Run: python3 -m unittest"""
import importlib, os, shutil, subprocess, sys, tempfile, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.join(os.path.dirname(HERE), "sakura")
TMP = tempfile.mkdtemp(prefix="sakura-test-")
os.environ.update(SAKURA_SETTINGS=os.path.join(TMP, "settings.toml"), SAKURA_STATE=os.path.join(TMP, "state"),
                  SAKURA_OUTER="sakura-test-none", SAKURA_INNER="sakura-test-none", COLORTERM="truecolor")
sys.path.insert(0, CODE)
import config  # noqa: E402


def fresh(*mods):
    """Re-import modules so they read the settings as they are now."""
    out = []
    for m in mods:
        if m in sys.modules:
            out.append(importlib.reload(sys.modules[m]))
        else:
            out.append(importlib.import_module(m))
    return out if len(out) > 1 else out[0]


def settings(text):
    with open(config.PATH, "w") as fh:
        fh.write(text)
    config._cache["mtime"] = None


class Settings(unittest.TestCase):
    def setUp(self):
        for p in (config.PATH,):
            if os.path.exists(p):
                os.remove(p)
        config._cache["mtime"] = None

    def test_defaults_without_a_file(self):
        self.assertEqual(config.get("dormant.minutes"), 10)
        self.assertFalse(config.addon("accounts"))
        self.assertEqual(config.get("colors.frame"), "#c83e2e")

    def test_init_writes_a_commented_file_that_round_trips(self):
        config.main(["init"])
        with open(config.PATH) as fh:
            text = fh.read()
        for s, k, _, help_ in config.SCHEMA:
            self.assertIn(f"# {help_}", text)
        config.set_value("dormant.minutes", "25")
        config.set_value("fisherman.tasks", "Read, Run ,Code")
        config.set_value("addons.vpn", "on")
        self.assertEqual(config.get("dormant.minutes"), 25)
        self.assertEqual(config.get("fisherman.tasks"), ["Read", "Run", "Code"])
        self.assertTrue(config.addon("vpn"))
        with open(config.PATH) as fh:
            self.assertIn("# Minutes without typing", fh.read())          # comments survive a set

    def test_bad_values_fall_back_to_defaults(self):
        settings('[desk]\nbox_width = "wide"\ntime_of_day = "noon"\nhide_key = "ctrl+]"\nfps = 999\n'
                 '[colors]\nframe = "red"\n[dormant]\nminutes = -5\n')
        self.assertEqual(config.get("desk.box_width"), 0.62)
        self.assertEqual(config.get("desk.time_of_day"), "auto")
        self.assertEqual(config.get("desk.hide_key"), "C-]")
        self.assertEqual(config.get("desk.fps"), 30)                         # clamped, not rejected
        self.assertEqual(config.get("colors.frame"), "#c83e2e")
        self.assertEqual(config.get("dormant.minutes"), 1)

    def test_a_broken_file_never_breaks_the_desk(self):
        settings("[desk\nthis is not toml")
        self.assertEqual(config.get("desk.box_width"), 0.62)

    def test_the_bar_shows_only_the_add_ons_that_are_on(self):
        settings("[addons]\naccounts = false\nvpn = false\n")
        off = config.tmux_inner()
        self.assertNotIn("range=user|accounts", off)
        self.assertNotIn("vpn.py badge", off)
        self.assertNotIn("bar.py tab", off)                                   # no quota badge on tabs
        settings("[addons]\naccounts = true\nvpn = true\n")
        on = config.tmux_inner()
        self.assertIn("range=user|accounts", on)
        self.assertIn("vpn.py badge", on)
        self.assertIn("bar.py tab", on)

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def test_the_generated_snippets_load_cleanly_in_tmux(self):
        for text in ("", "[desk]\nhide_key = \"M-h\"\n[addons]\naccounts = true\nvpn = true\n[colors]\nframe = \"#3a6ea5\"\n"):
            settings(text)
            config.write_tmux()
            for which in ("outer", "inner"):
                sock = f"sakura-test-conf-{os.getpid()}"
                r = subprocess.run(["tmux", "-L", sock, "-f", "/dev/null", "start-server", ";",
                                    "source-file", os.path.join(CODE, f"{which}.tmux.conf"), ";",
                                    "source-file", os.path.join(config.STATE, f"settings-{which}.conf"), ";",
                                    "kill-server"], capture_output=True, text=True)
                self.assertEqual(r.stdout + r.stderr, "", f"{which} with {text!r}")

    def test_the_sill_the_shell_draws_matches_the_frame_the_scene_draws(self):
        settings('[colors]\nframe = "#3a6ea5"\nseal = "#123456"\n')
        scene = fresh("scene")
        cells = scene.desk_frame(200, 60)
        x0, y0, w, h = scene.desk_box(200, 60)
        sill = cells[(x0 + 2, y0 + h - 1)][2]
        seal = cells[(x0 + w - 1 - 7, y0 + h - 1)][2]
        snippet = config.tmux_inner()
        self.assertIn(f"fill={config.hexc(sill)}", snippet)
        self.assertIn(f"bg={config.hexc(seal)} fg=#ffeee0] 桜", snippet)
        self.assertEqual(config.hexc(seal), "#123456")

    def test_the_box_width_setting_moves_the_box(self):
        settings("[desk]\nbox_width = 0.5\n")
        scene = fresh("scene")
        self.assertEqual(scene.desk_box(200, 60)[2], 100)
        self.assertEqual(scene.shell_size(200, 60), (98, 56))

    def test_the_scene_draws_with_custom_settings(self):
        settings('[desk]\nbox_width = 0.75\n[colors]\nframe = "#2e8b57"\n[addons]\nfisherman = false\n')
        scene, art = fresh("scene", "art")
        for W, H in ((207, 60), (100, 30)):
            for mode in art.MODES:
                sc = scene.Scene(W, H, mode, desk=True)
                sc.box_open = True
                f = sc.frame(time.monotonic(), 0.05)
                self.assertEqual((len(f), len(f[0])), (H, W))
                self.assertFalse(any(c[0] in {"▀", "▐", "▌", "█"} for r in f for c in r))
                self.assertEqual(sc.have, set())                              # no fisherman, no unlocks

    def test_the_intro_spells_whatever_name_is_set(self):
        settings('[you]\nname = "Ada Lovelace-King"\n')
        intro = fresh("intro")
        self.assertEqual(intro.NAME, ("ADA", "LOVELACE"))
        cells, top, bottom = intro.layout(160, 45)
        self.assertTrue(cells)
        for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
            self.assertIn(ch, intro.FONT)
            self.assertTrue(all(len(r) == 5 for r in intro.FONT[ch]) and len(intro.FONT[ch]) == 7, ch)

    def test_the_night_screen_shows_usage_only_with_the_accounts_add_on(self):
        settings("[addons]\naccounts = false\n")
        dormant = fresh("dormant")
        n = dormant.Night(150, 44)
        text = "\n".join("".join(c[0] for c in r) for r in n.frame(time.monotonic(), 0.1))
        self.assertIn("tabs", text)
        self.assertNotIn("claude", text.split("tabs")[0].lower().replace("claude-", ""))

    def test_dormant_reads_and_writes_its_settings_in_the_settings_file(self):
        dormant = fresh("dormant")
        self.assertEqual(dormant.cli(["25"]), 0)
        self.assertEqual(config.get("dormant.minutes"), 25)
        self.assertEqual(dormant.settings()["minutes"], 25)
        dormant.cli(["off"])
        self.assertFalse(config.get("dormant.enabled"))


if __name__ == "__main__":
    unittest.main()
