import io
import os
import shlex
import unittest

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
        self.assertIn("C-b", self.ctl("-s", "S1", "help")[1])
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
        self.assertIn("C-a", text)
        self.assertIn("F5 pause", text)
        code, out = self.ctl("-s", "S1", "help", "--prefix", "C-z", "--help-key", "none")
        self.assertIn("C-z", out)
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
        self.assertEqual(menu[5], "display-menu")
        for label in ("Hold next step", "Hold all steps: on", "Hold all steps: off", "Help"):
            self.assertIn(label, menu)
        self.assertTrue(any("display-popup" in a and "ctl -s S1 help" in a for a in menu))
        self.assertTrue(any("sticky on" in a for a in menu))
        self.assertEqual(len(self.find(cmds, "bind-key")), 3)
        for key in ("F9", "F10"):
            self.assertEqual(self.find(cmds, "bind-key", key), [])
        (status,) = self.find(cmds, "set-option", "status-right")
        hint = "C-b: p pause | h help | m menu"
        self.assertEqual(status[-1].split(" #(")[0],
                         "#{?client_prefix,#[reverse]%s#[noreverse],%s} | start=off end=0 reopen=off"
                         % (hint, hint))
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
                ["set-option", "status-left", " #S | "],
                ["set-option", "-wg", "window-status-format", " #I #W "],
                ["set-option", "-wg", "window-status-current-format", " #I #W "]):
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
        self.assertIn("bold", dict(c[-2:] for c in cmds)["window-status-current-style"])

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
        self.assertIn("C-a: x pause | m menu | F6 menu#[noreverse]", status[-1])
        self.assertNotIn("C-b", status[-1])
        (prefix,) = self.find(cmds, "set-option", "prefix")
        self.assertEqual(prefix[-1], "C-a")

    def menu_entries(self, cmds):
        (menu,) = self.find(cmds, "bind-key", "m")
        items = menu[menu.index("run-pi") + 1:]
        return [items[i:i + 3] for i in range(0, len(items), 3)]

    def test_menu_commands_never_write_to_a_pane(self):
        entries = self.menu_entries(self.cmds())
        self.assertEqual([e[0] for e in entries], [
            "Hold next step", "Hold all steps: on", "Hold all steps: off", "Help"])
        for label, _, command in entries[:3]:
            with self.subTest(entry=label):
                words = shlex.split(command)
                self.assertEqual(command.count("run-shell"), 1)
                self.assertIn("run-shell", words)
                inner = words[words.index("run-shell") + 2]
                self.assertTrue(inner.startswith("out=$(env RUN_PI_STATE_DIR=/st run-pi ctl -s S1 "))
                self.assertIn("2>&1)", inner)
                self.assertIn("display-message -- \"$out\"", inner)
                self.assertTrue(inner.endswith("exit 0"))
                self.assertNotIn("send-keys", command)
                self.assertNotIn("-t ", command.split("run-shell")[0])
        self.assertIn(" sticky on 2>&1", entries[1][2])
        self.assertIn(" sticky off 2>&1", entries[2][2])
        self.assertIn(" hold 2>&1", entries[0][2])
        self.assertTrue(entries[3][2].startswith("display-popup -E "))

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
        (popup,) = [a for a in menu if a.startswith("display-popup")]
        self.assertIn("--prefix C-a --hold-key x --help-key h --menu-key y", popup)
        cmds = self.cmds(hold_key=None)
        (menu,) = self.find(cmds, "bind-key", "m")
        self.assertIn("--hold-key none", " ".join(menu))

    def test_disabled_keys(self):
        cmds = self.cmds(hold_key=None, help_key=None, menu_key=None,
                         auto_start="clean", auto_end_bytes=500, auto_reopen="on")
        self.assertEqual(self.find(cmds, "bind-key"), [])
        (status,) = self.find(cmds, "set-option", "status-right")
        self.assertTrue(status[-1].startswith("start=clean end=500 reopen=on "))

    def test_custom_keys(self):
        cmds = self.cmds(hold_key="C-h", menu_key=None, help_key=None)
        self.assertEqual(len(self.find(cmds, "bind-key", "C-h")), 1)
        self.assertEqual(len(self.find(cmds, "bind-key")), 1)


class NoSettingsActionTest(unittest.TestCase):
    def test_socket_protocol_has_no_settings_action(self):
        self.assertEqual(set(protocol.ALLOWED_KEYS), {"run", "done"})
        for action in ("hold", "sticky", "settings", "config", "set"):
            with self.subTest(action=action):
                with self.assertRaises(protocol.ProtocolError):
                    protocol.parse_request(
                        ('{"action": "%s", "token": "t"}' % action).encode(), "S1")


if __name__ == "__main__":
    unittest.main()
