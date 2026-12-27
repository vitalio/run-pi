import io
import json
import os
import shlex
import unittest

import helpers
from helpers import TmpDirCase, run_cli
import ctl
import protocol
import runcli
import tmuxctl
from config import defaults


class CtlCase(TmpDirCase):
    def setUp(self):
        super().setUp()
        self.env = {"RUN_PI_STATE_DIR": self.tmp}
        self.hold_dir = os.path.join(self.tmp, "S1", "hold")
        os.makedirs(self.hold_dir)
        self.hold = runcli.hold_path(self.hold_dir)
        self.sticky = runcli.sticky_path(self.hold_dir)

    def ctl(self, *args):
        out = io.StringIO()
        return ctl.ctl_main(list(args), self.env, out), out.getvalue()


class CtlStateTest(CtlCase):
    def test_sticky_off_releases_limit_and_resets_count(self):
        runcli.write_auto(self.hold_dir, 3, 3)
        for name in ("sticky", "sticky-limit"):
            open(os.path.join(self.hold_dir, name), "w").close()
        self.assertEqual(self.ctl("-s", "S1", "status")[1],
                         "HOLD all (auto limit reached)\n")
        self.ctl("-s", "S1", "sticky", "off")
        self.assertFalse(os.path.exists(runcli.limit_path(self.hold_dir)))
        self.assertEqual(runcli.read_auto(self.hold_dir), (0, 3))
        self.assertEqual(self.ctl("-s", "S1", "status")[1], "auto 3 left\n")

    def test_status_shows_remaining_with_hold(self):
        runcli.write_auto(self.hold_dir, 1, 4)
        self.ctl("-s", "S1", "hold")
        self.assertEqual(self.ctl("-s", "S1", "status")[1], "HOLD | auto 3 left\n")

    def test_hold_creates_one_shot_file_only_in_hold_dir(self):
        self.assertEqual(self.ctl("-s", "S1", "hold")[0], 0)
        self.assertEqual(os.listdir(self.hold_dir), ["hold"])
        self.assertEqual(self.ctl("-s", "S1", "status")[1], "HOLD\n")

    def test_sticky_on_off_toggle(self):
        self.assertEqual(self.ctl("-s", "S1", "sticky", "on"), (0, "sticky on\n"))
        self.assertTrue(os.path.exists(self.sticky))
        self.assertEqual(self.ctl("-s", "S1", "status")[1], "HOLD all\n")
        self.assertEqual(self.ctl("-s", "S1", "sticky")[1], "sticky off\n")
        self.assertFalse(os.path.exists(self.sticky))
        self.assertEqual(self.ctl("-s", "S1", "sticky", "off")[1], "sticky off\n")
        self.assertEqual(self.ctl("-s", "S1", "status")[1], "\n")

    def test_help_lists_keys_and_none_disables(self):
        text = self.ctl("-s", "S1", "help")[1]
        self.assertIn("(Ctrl+b)", text)
        self.assertIn("q quit:", text)
        self.assertIn("auto-start: off | clean", text)
        path = self.write_config("[default]\nhold_key = none\n")
        self.env["RUN_PI_CONFIG"] = path
        self.assertIn("disabled", self.ctl("-s", "S1", "help")[1])

    def test_help_shows_cli_key_overrides(self):
        code, text = self.ctl("-s", "S1", "help", "--hold-key", "F7", "--menu-key", "none")
        self.assertEqual(code, 0)
        self.assertIn("F7 pause:", text)
        self.assertIn("disabled menu:", text)
        self.assertNotEqual(self.ctl("-s", "S1", "help", "--hold-key")[0], 0)
        self.assertNotEqual(self.ctl("-s", "S1", "help", "x")[0], 0)

    def test_help_text_shows_keys(self):
        self.env["RUN_PI_CONFIG"] = self.write_config(
            "[default]\nprefix = C-a\nhold_chord = F5\n")
        text = self.ctl("-s", "S1", "help")[1]
        self.assertIn("Ctrl+a", text)
        self.assertIn("F5 pause", text)
        code, out = self.ctl("-s", "S1", "help", "--prefix", "C-z", "--help-key", "none")
        self.assertIn("Ctrl+z", out)
        self.assertIn("disabled help", out)

    def test_errors(self):
        for args in (["-s", "S1", "bogus"], ["hold"], ["-s", "S1", "hold", "x"],
                     ["-s", "S1", "sticky", "maybe"], ["-s", "nope", "hold"],
                     ["-s", "../x", "hold"]):
            with self.subTest(args=args):
                code, _ = self.ctl(*args)
                self.assertNotEqual(code, 0)
        self.assertEqual(os.listdir(self.hold_dir), [])

    def test_cli_dispatch(self):
        code, out, _ = run_cli(["ctl", "-s", "S1", "sticky", "on"], self.env)
        self.assertEqual((code, out), (0, "sticky on\n"))
        self.assertIn("ctl -s S hold", run_cli(["--help"])[1])


class TmuxUiTest(unittest.TestCase):
    CTL = ["env", "RUN_PI_STATE_DIR=/st", "run-pi", "ctl", "-s", "S1"]

    def cmds(self, **over):
        settings = dict(defaults(), **over)
        return tmuxctl.Tmux("S1").ui_commands(settings, self.CTL)

    def find(self, cmds, verb, key=None):
        return [c for c in cmds if c[3] == verb and (key is None or key in c[4:6])]

    def test_default_bindings_and_status(self):
        cmds = self.cmds()
        self.assertTrue(all(c[:3] == ["tmux", "-L", "run-pi-S1"] for c in cmds))
        (prefix,) = self.find(cmds, "set-option", "prefix")
        self.assertEqual(prefix[4:], ["prefix", "C-b"])
        (hold,) = self.find(cmds, "bind-key", "p")
        self.assertNotEqual(hold[4], "-n")
        self.assertIn("ctl -s S1 hold", shlex.join(hold[5:]))
        self.assertNotIn(";", hold)
        sep = hold.index("\\;")
        self.assertEqual(hold[sep + 1:sep + 4], ["select-window", "-t", "run-pi-S1:run"])
        self.assertEqual(hold[-2:], ["display-message", "HOLD"])
        (help_,) = self.find(cmds, "bind-key", "h")
        self.assertEqual(help_[5:7], ["display-popup", "-E"])
        (menu,) = self.find(cmds, "bind-key", "m")
        self.assertEqual(menu[5:7], ["run-shell", "-b"])
        self.assertIn("ctl -s S1 menu ", menu[7])
        self.assertIn("--ctl-cmd", menu[7])
        (goto,) = self.find(cmds, "bind-key", "Tab")
        self.assertIn("ctl -s S1 goto --tmux tmux", goto[7])
        self.assertEqual(len(self.find(cmds, "bind-key")), 5)
        for key in ("F9", "F10"):
            self.assertEqual(self.find(cmds, "bind-key", key), [])
        (status,) = self.find(cmds, "set-option", "status-right")
        mark = "#[reverse]%s#[noreverse]"
        hint = " ".join(mark % k + rest for k, rest in (("p", "ause"),))
        hint += " #[reverse]Tab#[noreverse]:goto " + " ".join(
            mark % k + rest for k, rest in (("h", "elp"), ("m", "enu"), ("q", "uit")))
        self.assertEqual(status[-1].split(" #(")[0],
                         tmuxctl.STATE_LINE + "#{?client_prefix,#[fg=colour16 bg=colour208],}Ctrl+b, then %s"
                         "#{?client_prefix,#[default],} | auto-start: off | auto-end: off | auto-reopen: off"
                         % hint)
        self.assertIn("ctl -s S1 status", status[-1])

    def look(self, xclip, **over):
        settings = dict(defaults(), **over)
        return tmuxctl.Tmux("S1").look_commands(settings, xclip)

    def test_look_mouse_values_and_tabs(self):
        for value in ("on", "off"):
            with self.subTest(mouse=value):
                cmds = [c[3:] for c in self.look(False, mouse=value)]
                self.assertIn(["set-option", "mouse", value], cmds)
        cmds = [c[3:] for c in self.look(False)]
        for expected in (
                ["set-option", "-g", "set-clipboard", "on"],
                ["set-option", "-wg", "automatic-rename", "off"],
                ["set-option", "-wg", "allow-rename", "off"],
                ["set-option", "status-left", " #S | #{?client_prefix,PREFIX | ,}"],
                ["set-option", "-wg", "window-status-format", tmuxctl.TAB_FORMAT],
                ["set-option", "-wg", "window-status-current-format", tmuxctl.TAB_FORMAT]):
            self.assertIn(expected, cmds)
        tabs = [c for c in cmds if c[1:] and c[-2].startswith("window-status-")
                and c[1] != "-g"]
        self.assertEqual(len(tabs), 4)
        for c in tabs:
            with self.subTest(option=c[2]):
                self.assertEqual(c[1], "-wg")
        self.assertEqual([c for c in cmds if c[0] == "bind-key"], [])

    def test_look_bar_and_tab_styles_differ(self):
        cmds = [c[3:] for c in self.look(False)]
        styles = {c[-2]: dict(kv.split("=") for kv in c[-1].split(",") if "=" in kv)
                  for c in cmds if c[-2].endswith("-style")}
        names = ("status-style", "window-status-style", "window-status-current-style")
        for name in names:
            self.assertIn(name, styles)
        bgs = [styles[n]["bg"] for n in names]
        self.assertEqual(len(set(bgs)), 3)
        self.assertNotEqual(styles[names[0]]["bg"], "green")
        self.assertTrue(dict(c[-2:] for c in cmds)["window-status-current-style"].endswith(",bold"))

    def test_look_xclip_binds_drag_copy(self):
        binds = [c[3:] for c in self.look(True) if c[3] == "bind-key"]
        self.assertEqual(binds, [
            ["bind-key", "-T", table, "MouseDragEnd1Pane", "send-keys", "-X",
             "copy-pipe-and-cancel", "xclip -selection clipboard -in"]
            for table in ("copy-mode", "copy-mode-vi")])

    def test_start_sets_history_limit_first(self):
        first = tmuxctl.Tmux("S1").start_commands(["r"], ["s"], "/w")[0]
        self.assertEqual(first[3:12], ["start-server", ";", "set-option", "-g",
                                       "history-limit", "50000", ";", "new-session", "-d"])

    def test_status_text_for_custom_prefix(self):
        cmds = self.cmds(prefix="C-a", hold_key="x", help_key=None, menu_chord="F6")
        (status,) = self.find(cmds, "set-option", "status-right")
        self.assertIn("Ctrl+a, then #[reverse]x#[noreverse]:pause ", status[-1])
        self.assertIn("| F6:menu", status[-1].replace("#[reverse]", "").replace("#[noreverse]", ""))
        self.assertNotIn("Ctrl+b", status[-1])
        (prefix,) = self.find(cmds, "set-option", "prefix")
        self.assertEqual(prefix[-1], "C-a")

    def menu_entries(self, state=None, **over):
        settings = dict(defaults(), **over)
        argv = tmuxctl.Tmux("S1").menu_command(settings, self.CTL, state)
        items = argv[argv.index("run-pi") + 1:]
        return [items[i:i + 3] for i in range(0, len(items), 3)]

    def test_menu_entries_have_marks_and_explanations(self):
        entries = self.menu_entries({"hold_all": True, "auto_end": True})
        self.assertEqual([e[1] for e in entries], ["p", "g", "o", "s", "e", "r", "h", "q"])
        for label, _, _ in entries:
            self.assertIn(" - ", label)
        marked = [e[0].startswith("\u2713 ") for e in entries]
        self.assertEqual(marked, [False, False, True, False, True, False, False, False])
        self.assertTrue(all(e[0].startswith("  ") for e, m in zip(entries, marked) if not m))
        self.assertIn("up to 20000 bytes", entries[4][0])
        entries = self.menu_entries(auto_end_bytes=500)
        self.assertIn("up to 500 bytes", entries[4][0])
        self.assertNotIn("\u2713", "".join(e[0] for e in entries))

    def test_menu_commands_never_write_to_a_pane(self):
        entries = self.menu_entries()
        for label, _, command in entries[:6]:
            with self.subTest(entry=label):
                words = shlex.split(command)
                self.assertEqual(command.count("run-shell"), 1)
                inner = words[words.index("run-shell") + 2]
                self.assertTrue(inner.startswith("out=$("))
                self.assertIn("ctl -s S1 ", inner)
                self.assertIn("2>&1)", inner)
                self.assertIn("display-message -- \"$out\"", inner)
                self.assertTrue(inner.endswith("exit 0"))
                self.assertNotIn("send-keys", command)
        self.assertIn(" hold 2>&1", entries[0][2])
        self.assertIn(" goto --tmux tmux 2>&1", entries[1][2])
        self.assertIn("sticky toggle", entries[2][2])
        self.assertTrue(entries[6][2].startswith("display-popup -E "))
        self.assertIn("ctl -s S1 help", entries[6][2])
        self.assertTrue(entries[7][2].startswith("confirm-before"))

    def test_switches_reopen_the_menu(self):
        for label, _, command in self.menu_entries()[2:6]:
            with self.subTest(entry=label):
                inner = shlex.split(command)[2]
                first, second = inner.split(" && ")
                self.assertIn(" ctl -s S1 ", first)
                self.assertIn(" menu --prefix C-b ", second)
                self.assertIn("--auto-end-bytes 0", second)

    def test_hidden_entries_are_not_in_the_menu(self):
        entries = self.menu_entries(menu_items=["auto_end", "quit"])
        self.assertEqual([e[1] for e in entries], ["e", "q"])
        cmds = self.cmds(menu_items=["quit"])
        self.assertEqual(len(self.find(cmds, "bind-key")), 5)

    def test_hold_binding_output_is_captured(self):
        for key in ("p", "M-p"):
            cmds = self.cmds(hold_chord="M-p")
            (hold,) = self.find(cmds, "bind-key", key)
            shell = hold[hold.index("run-shell") + 2]
            with self.subTest(key=key):
                self.assertTrue(shell.startswith("out=$(env RUN_PI_STATE_DIR=/st run-pi ctl -s S1 hold 2>&1)"))
                self.assertIn("display-message -- ", shell)

    def test_chords_bind_without_prefix(self):
        cmds = self.cmds(hold_key=None, hold_chord="M-p")
        (hold,) = self.find(cmds, "bind-key", "M-p")
        self.assertEqual(hold[4], "-n")
        self.assertEqual(self.find(cmds, "bind-key", "p"), [])

    def test_help_popup_carries_effective_keys(self):
        cmds = self.cmds(hold_key="x", menu_key="y", prefix="C-a")
        (menu,) = self.find(cmds, "bind-key", "y")
        self.assertIn("--prefix C-a --hold-key x --goto-key Tab --help-key h --menu-key y", menu[7])
        cmds = self.cmds(hold_key=None)
        (menu,) = self.find(cmds, "bind-key", "m")
        self.assertIn("--hold-key none", " ".join(menu))
        (popup,) = [e[2] for e in self.menu_entries(hold_key="x", menu_key="y", prefix="C-a")
                    if e[2].startswith("display-popup")]
        self.assertIn("--prefix C-a --hold-key x --goto-key Tab --help-key h --menu-key y", popup)

    def test_disabled_keys(self):
        cmds = self.cmds(hold_key=None, goto_key=None, help_key=None, menu_key=None,
                         quit_key=None, auto_start="clean", auto_end_bytes=500, auto_reopen="on")
        self.assertEqual(self.find(cmds, "bind-key"), [])
        (status,) = self.find(cmds, "set-option", "status-right")
        self.assertTrue(status[-1].startswith(
            tmuxctl.STATE_LINE + "auto-start: clean | auto-end: up to 500 bytes | auto-reopen: on "))

    def test_custom_keys(self):
        cmds = self.cmds(hold_key="C-h", menu_key=None, help_key=None)
        self.assertEqual(len(self.find(cmds, "bind-key", "C-h")), 1)
        self.assertEqual(len(self.find(cmds, "bind-key")), 3)

    def test_quit_binding_confirms_before_killing_session(self):
        (quit_,) = self.find(self.cmds(), "bind-key", "q")
        self.assertEqual(quit_[5], "confirm-before")
        self.assertEqual(quit_[-1], "kill-session -t run-pi-S1")
        self.assertIn("(y/n)", quit_[7])
        self.assertNotIn("kill-session", " ".join(quit_[:-1]))
        (chord,) = self.find(self.cmds(quit_chord="F12"), "bind-key", "F12")
        self.assertEqual(chord[4], "-n")
        self.assertEqual(self.find(self.cmds(quit_key=None), "bind-key", "q"), [])

    def test_readable_key_names(self):
        for raw, text in (("C-b", "Ctrl+b"), ("M-p", "Alt+p"), ("C-M-x", "Ctrl+Alt+x"),
                          ("F5", "F5"), ("S-F5", "Shift+F5"), ("C-", "C-")):
            with self.subTest(raw=raw):
                self.assertEqual(tmuxctl.readable_key(raw), text)

    def test_prefix_highlights_only_the_key_segment(self):
        cmds = [c[3:] for c in tmuxctl.Tmux("S1").look_commands(dict(defaults()))]
        opts = {c[-2]: c[-1] for c in cmds}
        for name in ("status-style", "window-status-style", "window-status-current-style"):
            with self.subTest(option=name):
                self.assertNotIn("client_prefix", opts[name])
        text = tmuxctl.status_format(defaults(), "x")
        self.assertEqual(text.count("#{?client_prefix,#[fg=colour16 bg=colour208],}"), 1)
        self.assertEqual(text.count("#{?client_prefix,#[default],}"), 1)
        self.assertTrue(text.index("auto-start") > text.index("#[default]"))
        self.assertEqual(opts["status-left"], " #S | #{?client_prefix,PREFIX | ,}")


class SessionMenuTest(CtlCase):
    def setUp(self):
        super().setUp()
        self.stub = helpers.make_stub_tmux(self.tmp)
        self.cfg = self.write_config("[default]\nauto_end_bytes = 700\n")
        self.env["RUN_PI_CONFIG"] = self.cfg
        self.flags = ["--tmux", self.stub, "--ctl-cmd", "run-pi ctl -s S1"]

    def read(self, path):
        with open(path) as handle:
            return handle.read()

    def opened(self):
        with open(os.path.join(self.tmp, "tmux.log")) as handle:
            return [json.loads(line) for line in handle][-1]

    def labels(self):
        argv = self.opened()
        items = argv[argv.index("run-pi") + 1:]
        return items[::3]

    def test_menu_shows_live_state(self):
        self.assertEqual(self.ctl("-s", "S1", "menu", *self.flags)[0], 0)
        self.assertEqual(self.opened()[:3], ["-L", "run-pi-S1", "display-menu"])
        marks = [label.startswith("\u2713") for label in self.labels()]
        self.assertEqual(marks, [False, False, False, False, True, False, False, False])
        self.ctl("-s", "S1", "hold")
        self.ctl("-s", "S1", "sticky", "on")
        self.ctl("-s", "S1", "set", "auto_end", "on")
        self.ctl("-s", "S1", "set", "auto_reopen", "on")
        self.ctl("-s", "S1", "menu", *self.flags)
        marks = [label.startswith("\u2713") for label in self.labels()]
        self.assertEqual(marks, [True, False, True, False, True, True, False, False])
        self.assertIn("up to 700 bytes", self.labels()[4])

    def test_set_is_per_session_and_never_touches_the_config(self):
        before = self.read(self.cfg)
        code, text = self.ctl("-s", "S1", "set", "auto_start", "on")
        self.assertEqual((code, text), (0, "auto-start on\n"))
        s = defaults()
        eff = runcli.effective_settings(s, self.hold_dir)
        self.assertEqual((eff["auto_start"], s["auto_start"]), ("clean", "off"))
        env = runcli.RunCli(s, {}, runcli.hold_path(self.hold_dir)).env
        self.assertEqual(env["RUN_BLOCK_AUTO_CONFIRM_START"], "clean")
        self.ctl("-s", "S1", "set", "auto_start")
        env = runcli.RunCli(s, {}, runcli.hold_path(self.hold_dir)).env
        self.assertEqual(env["RUN_BLOCK_AUTO_CONFIRM_START"], "off")
        self.ctl("-s", "S1", "set", "auto_end", "on")
        env = runcli.RunCli(s, {}, runcli.hold_path(self.hold_dir)).env
        self.assertEqual(env["RUN_BLOCK_AUTO_CONFIRM_END_BYTES"], "700")
        self.assertEqual(self.read(self.cfg), before)

    def test_auto_end_uses_documented_default_without_config_value(self):
        self.env["RUN_PI_CONFIG"] = self.write_config("[default]\n", "empty")
        self.ctl("-s", "S1", "set", "auto_end", "on")
        eff = runcli.effective_settings(defaults(), self.hold_dir)
        self.assertEqual(eff["auto_end_bytes"], 20000)
        self.ctl("-s", "S1", "set", "auto_end", "off")
        self.assertEqual(runcli.effective_settings(defaults(), self.hold_dir)["auto_end_bytes"], 0)

    def test_hidden_entries_and_errors(self):
        self.ctl("-s", "S1", "menu", "--menu-items", "quit,auto_end", *self.flags)
        self.assertEqual(len(self.labels()), 2)
        for args in (["menu"], ["menu", "--menu-items", "bogus", *self.flags],
                     ["set", "nope"], ["set", "auto_end", "maybe"],
                     ["set", "auto_end", "--hold-key", "x"]):
            with self.subTest(args=args):
                self.assertEqual(self.ctl("-s", "S1", *args)[0], 2)

    def test_invalid_override_file_is_ignored(self):
        with open(os.path.join(self.hold_dir, "opt-auto_start"), "w") as handle:
            handle.write("bogus")
        self.assertEqual(runcli.effective_settings(defaults(), self.hold_dir)["auto_start"], "off")


class NoSettingsActionTest(unittest.TestCase):
    def test_socket_protocol_has_no_settings_action(self):
        self.assertEqual(set(protocol.ALLOWED_KEYS), {"run", "done", "state"})
        self.assertEqual(protocol.STATES, ("reply", "idle"))
        for action in ("hold", "sticky", "settings", "config", "set"):
            with self.subTest(action=action):
                with self.assertRaises(protocol.ProtocolError):
                    protocol.parse_request(
                        ('{"action": "%s", "token": "t"}' % action).encode(), "S1")


if __name__ == "__main__":
    unittest.main()
