import os
import unittest
from unittest import mock

from helpers import TmpDirCase, run_cli
import config
from config import ConfigError


class LoadSettingsTest(TmpDirCase):
    def settings(self, text=None, flags=None, env=None):
        env = dict(env or {})
        if text is not None:
            env["RUN_PI_CONFIG"] = self.write_config(text)
        else:
            env.setdefault("RUN_PI_CONFIG", os.path.join(self.tmp, "none"))
        return config.load_settings(env, flags or {})

    def test_defaults_without_default_config_file(self):
        home = os.path.join(self.tmp, "home")
        os.makedirs(home)
        old = os.environ.get("HOME")
        os.environ["HOME"] = home
        self.addCleanup(lambda: os.environ.__setitem__("HOME", old) if old
                        else os.environ.pop("HOME", None))
        s = config.load_settings({}, {})
        for key, (default, _) in config.SCHEMA.items():
            self.assertEqual(s[key], default)
        self.assertTrue(s["config_path"].endswith("/.config/run-pi/config"))
        self.assertTrue(s["state_dir"].endswith("/.local/state/run-pi"))

    def test_precedence_flag_over_config_over_default(self):
        text = "[default]\nmodel = cfg\nthinking = low\nauto_start = clean\n"
        s = self.settings(text, {"model": "flag", "auto_end_bytes": "5"})
        self.assertEqual(s["model"], "flag")
        self.assertEqual(s["thinking"], "low")
        self.assertEqual(s["auto_start"], "clean")
        self.assertEqual(s["auto_end_bytes"], 5)
        self.assertEqual(s["auto_reopen"], "on")

    def test_flag_list_replaces_config_list(self):
        s = self.settings("[default]\nextensions = /a.js, /b.js\n",
                          {"extensions": "/c.js"})
        self.assertEqual(s["extensions"], ["/c.js"])

    def test_all_keys_parse(self):
        s = self.settings(
            "[default]\nmodel = m ; note\nthinking = high\n"
            "extensions = /a.js,\n  /b.js\nauto_start = clean\n"
            "auto_allow = git-history, net\nauto_end_bytes = 20000\n"
            "auto_reopen = off\nlarge_output_bytes = 9\ntool_result_max_bytes = 8\n"
            "prefix = C-a\nhold_key = C-h\nmenu_key = none\nhelp_chord = F5\n")
        self.assertEqual(s["model"], "m")
        self.assertEqual(s["extensions"], ["/a.js", "/b.js"])
        self.assertEqual(s["auto_allow"], ["git-history", "net"])
        self.assertEqual(s["auto_end_bytes"], 20000)
        self.assertEqual(s["auto_reopen"], "off")
        self.assertEqual((s["large_output_bytes"], s["tool_result_max_bytes"]), (9, 8))
        self.assertEqual((s["hold_key"], s["menu_key"]), ("C-h", None))
        self.assertEqual((s["prefix"], s["help_chord"], s["hold_chord"]), ("C-a", "F5", None))

    def test_mouse_values(self):
        self.assertEqual(self.settings("")["mouse"], "on")
        self.assertEqual(self.settings("[default]\nmouse = off\n")["mouse"], "off")
        with self.assertRaises(config.ConfigError):
            self.settings("[default]\nmouse = maybe\n")

    def test_shell_values(self):
        self.assertEqual(self.settings("")["shell"], "on")
        self.assertEqual(self.settings("[default]\nshell = off\n")["shell"], "off")
        with self.assertRaises(config.ConfigError):
            self.settings("[default]\nshell = yes\n")

    def test_card_frame_values(self):
        self.assertEqual(self.settings("")["card_frame"], "full")
        s = self.settings("[default]\ncard_frame = open\n")
        self.assertEqual(s["card_frame"], "open")
        with self.assertRaises(ConfigError) as cm:
            self.settings("[default]\ncard_frame = round\n")
        self.assertIn("card_frame", str(cm.exception))
        self.assertIn("open, full", str(cm.exception))

    def test_default_keys(self):
        s = self.settings("")
        self.assertEqual([s[k] for k in config.KEY_NAMES],
                         ["C-b", "p", "g", "h", "m", "q", "s", "i", "z", "l"] + [None] * 9)

    def test_lock_keys_are_checked_for_duplicates(self):
        for text in ("lock_key = p\n", "lock_chord = F5\nzoom_chord = F5\n"):
            with self.subTest(text=text), self.assertRaises(ConfigError) as cm:
                self.settings("[default]\n" + text)
            self.assertIn("must differ", str(cm.exception))
        s = self.settings("[default]\nlock_key = none\nlock_chord = M-l\n")
        self.assertEqual((s["lock_key"], s["lock_chord"]), (None, "M-l"))

    def test_focus_has_one_default_for_every_layout(self):
        self.assertEqual(config.defaults()["focus"], "auto")
        for layout in config.LAYOUTS:
            with self.subTest(layout=layout):
                s = self.settings("[default]\nlayout = %s\n" % layout)
                self.assertEqual(s["focus"], "auto")
                s = self.settings("[default]\nlayout = %s\nfocus = manual\n" % layout)
                self.assertEqual(s["focus"], "manual")

    def test_attention_settings(self):
        s = self.settings("")
        self.assertEqual((s["focus"], s["bell_confirm"], s["bell_reply"]),
                         ("auto", "off", "off"))
        s = self.settings("[default]\nfocus = manual\nbell_reply = on\ngoto_key = none\n")
        self.assertEqual((s["focus"], s["bell_reply"], s["goto_key"]), ("manual", "on", None))
        for bad in ("focus = sometimes", "bell_confirm = loud"):
            with self.subTest(bad=bad):
                with self.assertRaises(config.ConfigError):
                    self.settings("[default]\n%s\n" % bad)

    def test_env_paths(self):
        s = self.settings("", env={"RUN_PI_STATE_DIR": "/st"})
        self.assertEqual(s["state_dir"], "/st")

    def test_invalid_values(self):
        cases = {
            "model": ["", "a\x01b"],
            "thinking": ["max", ""],
            "extensions": ["/a\x01"],
            "auto_start": ["on", "Clean"],
            "auto_allow": ["Git", "a b", "-x"],
            "auto_end_bytes": ["-1", "x", "1.5", "", "\u0663"],
            "auto_reopen": ["yes"],
            "auto_max_steps": ["-1", "x", ""],
            "large_output_bytes": ["0", "abc"],
            "card_frame": ["closed", "Full", ""],
            "tool_result_max_bytes": ["0"],
            "hold_key": ["F 9", "-x", ""],
            "menu_key": ["a;b"],
            "prefix": ["C b"],
            "help_chord": ["a;b"],
        }
        for key, raws in cases.items():
            for raw in raws:
                with self.subTest(key=key, raw=raw):
                    with self.assertRaises(ConfigError) as cm:
                        config.load_settings({}, {key: raw})
                    self.assertIn(key, str(cm.exception))

    def test_invalid_value_in_file_names_path_and_key(self):
        with self.assertRaises(ConfigError) as cm:
            self.settings("[default]\nauto_start = maybe\n")
        self.assertIn("auto_start", str(cm.exception))
        self.assertIn(self.tmp, str(cm.exception))

    def test_unknown_key(self):
        with self.assertRaises(ConfigError) as cm:
            self.settings("[default]\nmodle = x\n")
        self.assertIn("unknown key 'modle'", str(cm.exception))
        with self.assertRaises(ConfigError):
            self.settings("[default]\nModel = x\n")

    def test_unknown_or_extra_sections(self):
        for text in ("[work]\nmodel = x\n", "[default]\n[plan]\n", "[DEFAULT]\nmodel = x\n"):
            with self.subTest(text=text):
                with self.assertRaises(ConfigError) as cm:
                    self.settings(text)
                self.assertIn("unknown section", str(cm.exception))

    def test_malformed_files(self):
        for text in ("model = x\n", "[default]\nmodel = a\nmodel = b\n",
                     "[default]\nnonsense\n", "[default\n"):
            with self.subTest(text=text):
                with self.assertRaises(ConfigError):
                    self.settings(text)

    def test_percent_is_literal(self):
        self.assertEqual(self.settings("[default]\nmodel = a%b\n")["model"], "a%b")

    def test_explicit_config_missing_is_error(self):
        with self.assertRaises(ConfigError) as cm:
            self.settings()
        self.assertIn("cannot read", str(cm.exception))

    def test_non_utf8_file(self):
        path = os.path.join(self.tmp, "bin")
        with open(path, "wb") as handle:
            handle.write(b"[default]\nmodel = \xff\n")
        with self.assertRaises(ConfigError) as cm:
            config.load_settings({"RUN_PI_CONFIG": path}, {})
        self.assertIn("UTF-8", str(cm.exception))

    def test_duplicate_keys_rejected(self):
        for text in ("hold_key = x\nmenu_key = x\n", "hold_key = h\n",
                     "hold_chord = F5\nmenu_chord = F5\n", "interrupt_key = p\n",
                     "hold_key = i\n", "interrupt_chord = F5\nquit_chord = F5\n",
                     "zoom_key = h\n", "zoom_chord = F5\nhold_chord = F5\n"):
            with self.subTest(text=text):
                with self.assertRaises(ConfigError) as cm:
                    self.settings("[default]\n" + text)
                self.assertIn("must differ", str(cm.exception))

    def test_zoom_keys_from_config_and_flags(self):
        s = self.settings("[default]\nzoom_key = none\nzoom_chord = M-z\n")
        self.assertEqual((s["zoom_key"], s["zoom_chord"]), (None, "M-z"))
        self.assertEqual(s["sources"]["zoom_key"], "config")
        path = os.path.join(self.tmp, "zoom.cfg")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("[default]\nzoom_key = x\n")
        s = config.load_settings({"RUN_PI_CONFIG": path}, {"zoom_key": "Z", "zoom_chord": "none"})
        self.assertEqual((s["zoom_key"], s["zoom_chord"]), ("Z", None))
        self.assertEqual(s["sources"]["zoom_key"], "flag")
        with self.assertRaises(ConfigError):
            config.parse_value("zoom_key", "a b")

    def test_disabled_duplicates_allowed(self):
        s = self.settings("[default]\nhold_key = none\nhelp_key = none\nmenu_key = none\n")
        self.assertEqual((s["hold_key"], s["help_key"], s["menu_key"]), (None,) * 3)

    def test_defaults_are_not_shared(self):
        a = config.defaults()
        a["extensions"].append("x")
        self.assertEqual(config.defaults()["extensions"], [])


class MenuItemsTest(TmpDirCase):
    def test_default_all_and_order_kept(self):
        self.assertEqual(config.defaults()["menu_items"], list(config.MENU_ITEMS))
        self.assertEqual(config.parse_value("menu_items", "quit, help,quit"), ["quit", "help"])
        self.assertEqual(config.parse_value("menu_items", "interrupt,quit"), ["interrupt", "quit"])
        self.assertEqual(config.parse_value("menu_items", "zoom,shell"), ["zoom", "shell"])
        self.assertEqual(config.MENU_ITEMS.index("interrupt"), config.MENU_ITEMS.index("goto") + 1)

    def test_unknown_or_empty_is_a_usage_error(self):
        for raw in ("hold,bogus", " , "):
            with self.subTest(raw=raw):
                with self.assertRaises(config.ConfigError):
                    config.parse_value("menu_items", raw)
        code, _, err = run_cli(["--menu-items", "bogus"], {})
        self.assertEqual(code, 2)
        self.assertIn("menu_items", err)

    def test_flag_overrides_config(self):
        path = self.write_config("[default]\nmenu_items = hold\n")
        s = config.load_settings({"RUN_PI_CONFIG": path}, {"menu_items": "quit"})
        self.assertEqual(s["menu_items"], ["quit"])


class LabelTest(TmpDirCase):
    def test_default_and_literal_text(self):
        self.assertEqual(config.defaults()["label"], config.DEFAULT_LABEL)
        for raw in ("my-agent", "a #S %d", "caf\u00e9", "\u65e5\u672c\u8a9e",
                    "x" * config.LABEL_MAX_CHARS):
            with self.subTest(raw=raw):
                self.assertEqual(config.parse_value("label", " %s " % raw), raw)

    def test_config_file_value_and_source(self):
        env = {"RUN_PI_CONFIG": self.write_config("[default]\nlabel = my #agent\n")}
        settings = config.load_settings(env, {})
        self.assertEqual((settings["label"], settings["sources"]["label"]),
                         ("my #agent", "config"))

    def test_invalid_values_name_the_reason(self):
        limit = "at most %d" % config.LABEL_MAX_CHARS
        cases = {"": "non-empty", "   ": "non-empty", "a\tb": "control", "a\nb": "control",
                 "a\x7fb": "control", "a\x85b": "control", "a\u2028b": "control",
                 "x" * (config.LABEL_MAX_CHARS + 1): limit}
        for raw, reason in cases.items():
            with self.subTest(raw=raw), self.assertRaises(ConfigError) as cm:
                config.parse_value("label", raw)
            self.assertEqual(str(cm.exception).count(reason), 1)
            self.assertEqual(str(cm.exception).count("'label'"), 1)


class LayoutKeysTest(unittest.TestCase):
    def test_layout_defaults_and_choices(self):
        from config import ConfigError, defaults, parse_value
        d = defaults()
        self.assertEqual((d["layout"], d["split_ratio"], d["split_min_cols"]), ("auto", 50, 160))
        for value in ("tabs", "split", "auto"):
            with self.subTest(value=value):
                self.assertEqual(parse_value("layout", value), value)
        with self.assertRaises(ConfigError):
            parse_value("layout", "grid")

    def test_split_ratio_range(self):
        from config import ConfigError, parse_value
        for raw, want in (("10", 10), ("50", 50), ("90", 90)):
            with self.subTest(raw=raw):
                self.assertEqual(parse_value("split_ratio", raw), want)
        for raw in ("9", "91", "0", "x", "-5", ""):
            with self.subTest(raw=raw), self.assertRaises(ConfigError) as ctx:
                parse_value("split_ratio", raw)
            self.assertIn("expected integer 10-90", str(ctx.exception))

    def test_split_min_cols_is_positive(self):
        from config import ConfigError, parse_value
        self.assertEqual(parse_value("split_min_cols", "1"), 1)
        with self.assertRaises(ConfigError) as ctx:
            parse_value("split_min_cols", "0")
        self.assertIn("expected integer >= 1", str(ctx.exception))


class SourcesTest(TmpDirCase):
    def load(self, text, flags):
        return config.load_settings({"RUN_PI_CONFIG": self.write_config(text)}, flags)

    def load_default(self):
        """Settings from the default config location under an empty HOME."""
        with mock.patch.dict(os.environ, {"HOME": self.tmp}):
            return config.load_settings({}, {})

    def test_sources_follow_precedence(self):
        s = self.load("[default]\nmodel = cfg\nthinking = low\n",
                      {"model": "flag", "focus": "manual", "layout": None})
        src = s["sources"]
        self.assertEqual((src["model"], src["thinking"], src["focus"], src["layout"]),
                         ("flag", "config", "flag", "default"))
        self.assertEqual(set(src), set(config.SCHEMA) | {"config_path"})
        self.assertEqual(src["config_path"], "RUN_PI_CONFIG")

    def test_default_config_path_source(self):
        s = self.load_default()
        self.assertEqual(s["sources"]["config_path"], "default")

    def test_raw_value(self):
        for value, want in ((None, "none"), ([], ""), (["a", "b"], "a,b"), (5, "5"),
                            ("on", "on")):
            with self.subTest(value=value):
                self.assertEqual(config.raw_value(value), want)

    def test_report_lists_every_key_once(self):
        s = self.load("[default]\nauto_allow = net, docs\n", {"auto_end_bytes": "9"})
        lines = config.settings_report(s).splitlines()
        self.assertEqual(lines[0], "config file: %s (from RUN_PI_CONFIG)" % s["config_path"])
        rows = [line.split(None, 2) for line in lines[3:]]
        self.assertEqual(lines[2].split(), ["KEY", "SOURCE", "VALUE"])
        self.assertEqual([r[0] for r in rows], list(config.SCHEMA))
        rows = {r[0]: r[1:] for r in rows}
        self.assertEqual(rows["auto_allow"], ["config", "net,docs"])
        self.assertEqual(rows["auto_end_bytes"], ["flag", "9"])
        self.assertEqual(rows["model"], ["default", "none"])
        self.assertEqual(rows["extensions"], ["default", "none"])

    def test_report_marks_missing_default_file_and_live_changes(self):
        s = self.load_default()
        s["config_path"] = os.path.join(self.tmp, "missing")
        live = dict(s, focus="manual")
        text = config.settings_report(s, live)
        self.assertTrue(text.startswith("config file: %s (default location, not found)\n"
                                        % s["config_path"]))
        self.assertEqual(text.count("\nfocus "), 1)
        (row,) = [line for line in text.splitlines() if line.startswith("focus ")]
        self.assertEqual(row.split(), ["focus", "session", "manual"])


class HelpFileTest(TmpDirCase):
    def write(self, data, name="help.md"):
        path = os.path.join(self.tmp, name)
        with open(path, "wb") as handle:
            handle.write(data)
        return path

    def test_path_is_absolute_and_checked(self):
        self.assertEqual(config.parse_value("help_file", " h.md "), os.path.abspath("h.md"))
        self.assertEqual(config.parse_value("help_file", "~/h.md"),
                         os.path.join(os.path.expanduser("~"), "h.md"))
        self.assertIsNone(config.defaults()["help_file"])
        for raw in ("", " ", "a\tb"):
            with self.subTest(raw=raw):
                with self.assertRaises(ConfigError):
                    config.parse_value("help_file", raw)

    def test_size_limit_is_inclusive(self):
        limit = config.HELP_FILE_MAX_BYTES
        self.assertEqual(len(config.read_help_file(self.write(b"a" * limit))), limit)
        path = self.write(b"a" * (limit + 1))
        with self.assertRaises(ConfigError) as caught:
            config.read_help_file(path)
        self.assertEqual(str(caught.exception),
                         "help file %s: larger than %d bytes" % (path, limit))

    def test_unusable_files_name_the_path(self):
        fifo = os.path.join(self.tmp, "fifo")
        os.mkfifo(fifo)
        cases = ((os.path.join(self.tmp, "gone.md"), "cannot read"),
                 (self.tmp, "not a regular file"), (fifo, "not a regular file"),
                 (self.write(b"\xff\xfe"), "not valid UTF-8"))
        for path, reason in cases:
            with self.subTest(reason=reason, path=path):
                with self.assertRaises(ConfigError) as caught:
                    config.read_help_file(path)
                self.assertTrue(str(caught.exception).startswith(
                    "help file %s: %s" % (path, reason)))

    def test_utf8_text_is_returned(self):
        self.assertEqual(config.read_help_file(self.write("caf\u00e9\n".encode())), "caf\u00e9\n")


if __name__ == "__main__":
    unittest.main()
