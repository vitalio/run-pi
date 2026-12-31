import contextlib
import io
import json
import os
import shlex
import signal
import unittest
from unittest import mock

import helpers
from helpers import TmpDirCase, run_cli
import ctl
import protocol
import runcli
import tmuxctl
import config
from config import defaults


class CtlCase(TmpDirCase):
    def setUp(self):
        super().setUp()
        self.env = {"RUN_PI_STATE_DIR": self.tmp,
                    "RUN_PI_CONFIG": os.path.join(self.tmp, "config")}
        with open(self.env["RUN_PI_CONFIG"], "w", encoding="utf-8") as handle:
            handle.write("[default]\n")
        self.hold_dir = os.path.join(self.tmp, "S1", "hold")
        os.makedirs(self.hold_dir)
        self.hold = runcli.hold_path(self.hold_dir)
        self.sticky = runcli.sticky_path(self.hold_dir)

    def ctl(self, *args):
        out = io.StringIO()
        return ctl.ctl_main(list(args), self.env, out), out.getvalue()

    def press_hold(self):
        """`ctl hold` against a stub tmux that logs its calls to `tmux.log`."""
        return self.ctl("-s", "S1", "hold", "--tmux", helpers.make_stub_tmux(self.tmp))

    def tmux_calls(self):
        with open(os.path.join(self.tmp, "tmux.log")) as handle:
            return [json.loads(line) for line in handle]


class CtlStateTest(CtlCase):
    LAUNCH = ("--auto-start", "off", "--auto-end-bytes", "0", "--auto-reopen", "off",
              "--auto-max-steps", "5")
    AUTO = tmuxctl.AUTO_MARK

    def status(self, *launch):
        return self.ctl("-s", "S1", "status", *(launch or self.LAUNCH))[1]

    def switch(self, name, mode):
        self.ctl("-s", "S1", "set", name, mode, *self.LAUNCH[:6])

    def test_status_without_auto_shows_no_marker(self):
        defaults = ("--auto-start", "off", "--auto-end-bytes", "0")
        self.assertEqual(self.ctl("-s", "S1", "status", *defaults), (0, "\n"))
        self.assertEqual(self.status(), "\n")
        self.switch("auto_reopen", "on")
        self.assertEqual(self.status(), "\n")

    def test_status_marks_auto_from_live_session_switches(self):
        self.switch("auto_start", "on")
        self.assertEqual(self.status(), self.AUTO + "\n")
        self.switch("auto_start", "off")
        self.switch("auto_end", "on")
        self.assertEqual(self.status(), self.AUTO + "\n")
        self.switch("auto_end", "off")
        self.assertEqual(self.status(), "\n")

    def test_status_marks_auto_from_launch_values(self):
        cases = {("--auto-start", "clean"): self.AUTO + "\n",
                 ("--auto-end-bytes", "1500"): self.AUTO + "\n",
                 ("--auto-reopen", "on"): "\n"}
        for launch, text in cases.items():
            with self.subTest(launch=launch):
                self.assertEqual(self.ctl("-s", "S1", "status", *launch), (0, text))

    def test_status_combines_auto_with_hold_and_remaining(self):
        launch = ("--auto-start", "clean")
        self.ctl("-s", "S1", "hold")
        self.assertEqual(self.status(*launch), self.AUTO + " HOLD\n")
        runcli.write_auto(self.hold_dir, 1, 4)
        self.assertEqual(self.status(*launch), self.AUTO + " HOLD | auto 3 left\n")
        self.ctl("-s", "S1", "sticky", "on")
        self.assertEqual(self.status(*launch), self.AUTO + " HOLD all\n")

    def test_status_shows_time_since_the_last_model_answer(self):
        runcli.write_wait(self.hold_dir, 1000.0)
        with mock.patch.object(ctl.time, "time", return_value=1083.5):
            self.assertEqual(self.status(), "1:23\n")
            self.ctl("-s", "S1", "hold")
            self.assertEqual(self.status("--auto-start", "clean"), self.AUTO + " HOLD | 1:23\n")
        with mock.patch.object(ctl.time, "time", return_value=4600.0):
            self.assertEqual(self.status(), "HOLD | 1:00:00\n")
        runcli.clear_wait(self.hold_dir)
        self.assertEqual(self.status(), "HOLD\n")

    def test_status_rejects_bad_flags(self):
        for args in (["x"], ["--bogus", "1"], ["--auto-start", "maybe"],
                     ["--auto-max-steps"]):
            with self.subTest(args=args):
                self.assertEqual(self.ctl("-s", "S1", "status", *args), (2, ""))
        self.assertEqual(self.ctl("-s", "nope", "status")[0], 2)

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
        self.press_hold()
        self.assertEqual(self.ctl("-s", "S1", "status")[1], "HOLD | auto 3 left\n")

    def test_hold_creates_one_shot_file_only_in_hold_dir(self):
        self.assertEqual(self.press_hold(), (0, "HOLD\n"))
        self.assertEqual(sorted(os.listdir(self.hold_dir)), ["hold", "pause-request"])
        self.assertEqual(self.ctl("-s", "S1", "status")[1], "HOLD\n")
        self.assertEqual(self.tmux_calls(), [["-L", "run-pi-S1", "set-option", "-t",
                                              "run-pi-S1", "@runpi_pause", "1"]])

    def test_hold_pressed_again_cancels_the_pending_pause(self):
        self.press_hold()
        self.assertEqual(self.press_hold(), (0, "HOLD canceled\n"))
        self.assertEqual(os.listdir(self.hold_dir), [])
        self.assertEqual(self.ctl("-s", "S1", "status")[1], "\n")
        self.assertEqual(self.tmux_calls()[-1], ["-L", "run-pi-S1", "set-option", "-u",
                                                 "-t", "run-pi-S1", "@runpi_pause"])
        self.assertEqual(self.press_hold(), (0, "HOLD\n"))

    def test_cancel_keeps_a_hold_it_did_not_create(self):
        for owner in ("served", "sticky"):
            with self.subTest(owner=owner):
                open(self.hold, "w").close()
                if owner == "sticky":
                    open(self.sticky, "w").close()
                self.press_hold()
                self.assertEqual(self.press_hold(), (0, "HOLD canceled\n"))
                self.assertTrue(os.path.exists(self.hold))
                self.assertFalse(os.path.exists(runcli.pause_path(self.hold_dir)))
        os.unlink(self.sticky)
        os.unlink(self.hold)
        self.press_hold()
        open(self.sticky, "w").close()
        self.assertEqual(self.press_hold(), (0, "HOLD canceled\n"))
        self.assertTrue(os.path.exists(self.hold))

    def test_hold_during_the_pause_keeps_it(self):
        open(self.hold, "w").close()
        with open(runcli.pause_path(self.hold_dir), "w") as handle:
            handle.write(runcli.PAUSE_SERVED)
        self.assertEqual(self.press_hold(), (0, "HOLD\n"))
        self.assertTrue(os.path.exists(self.hold))
        with open(runcli.pause_path(self.hold_dir)) as handle:
            self.assertEqual(handle.read(), runcli.PAUSE_SERVED)
        self.assertEqual(self.tmux_calls(), [["-L", "run-pi-S1", "set-option", "-t",
                                              "run-pi-S1", "@runpi_pause", "1"]])

    def test_hold_rejects_other_flags(self):
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(self.ctl("-s", "S1", "hold", "--focus", "auto")[0], 2)
        self.assertIn("accepted flags: --panes, --tmux", err.getvalue())
        self.assertEqual(os.listdir(self.hold_dir), [])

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
        self.assertIn("i interrupt:", text)
        path = self.write_config("[default]\nhold_key = none\n")
        self.env["RUN_PI_CONFIG"] = path
        self.assertIn("disabled", self.ctl("-s", "S1", "help")[1])

    def test_help_shows_cli_key_overrides(self):
        code, text = self.ctl("-s", "S1", "help", "--hold-key", "F7", "--menu-key", "none")
        self.assertEqual(code, 0)
        self.assertIn("F7 pause:", text)
        self.assertIn("disabled menu:", text)
        self.assertIn("z zoom:", self.ctl("-s", "S1", "help")[1])
        code, text = self.ctl("-s", "S1", "help", "--zoom-key", "none", "--zoom-chord", "M-z")
        self.assertEqual(code, 0)
        self.assertIn("disabled zoom:", text)
        self.assertIn("Alt+z zoom:", text)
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

    def help_file(self, text):
        path = os.path.join(self.tmp, "help.md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def test_help_appends_the_help_file_after_the_builtin_help(self):
        base = self.ctl("-s", "S1", "help")[1]
        path = self.help_file("# Wrapper\nwrap up  stop the wrapper\n")
        code, text = self.ctl("-s", "S1", "help", "--help-file", path)
        self.assertEqual((code, text), (0, base + "\nWrapper\nwrap up  stop the wrapper\n"))
        self.assertEqual(self.help_file("changed\n"), path)
        self.assertEqual(self.ctl("-s", "S1", "help", "--help-file", path)[1],
                         base + "\nchanged\n")

    def test_vanished_help_file_shows_a_one_line_notice(self):
        base = self.ctl("-s", "S1", "help")[1]
        path = os.path.join(self.tmp, "gone.md")
        code, text = self.ctl("-s", "S1", "help", "--help-file", path)
        self.assertEqual(code, 0)
        self.assertTrue(text.startswith(base + "\n"))
        tail = text[len(base) + 1:]
        self.assertEqual(tail.count("\n"), 1)
        self.assertTrue(tail.startswith("help file %s: cannot read:" % path))

    def test_errors(self):
        for args in (["-s", "S1", "bogus"], ["hold"], ["-s", "S1", "hold", "x"],
                     ["-s", "S1", "sticky", "maybe"], ["-s", "nope", "hold"],
                     ["-s", "../x", "hold"]):
            with self.subTest(args=args):
                code, _ = self.ctl(*args)
                self.assertNotEqual(code, 0)
        self.assertEqual(os.listdir(self.hold_dir), [])

    @helpers.requires_proc
    def test_interrupt_signals_only_the_recorded_pid(self):
        self.assertTrue(runcli.write_step_pid(self.hold_dir, os.getpid()))
        with mock.patch.object(ctl.os, "kill") as kill:
            self.assertEqual(self.ctl("-s", "S1", "interrupt"), (0, ""))
        kill.assert_called_once_with(os.getpid(), signal.SIGINT)
        self.assertTrue(os.path.exists(runcli.step_pid_path(self.hold_dir)))

    @helpers.requires_proc
    def test_interrupt_without_a_running_step_sends_nothing(self):
        start = runcli.process_start_time(os.getpid())
        path = runcli.step_pid_path(self.hold_dir)
        for name, text in (("no file", None),
                           ("start mismatch", "%d %d" % (os.getpid(), start + 1)),
                           ("gone pid", "%d %d" % (2 ** 31 - 1, start)), ("malformed", "x")):
            with self.subTest(case=name):
                if text is None:
                    runcli.clear_step_pid(self.hold_dir)
                else:
                    with open(path, "w") as handle:
                        handle.write(text)
                with mock.patch.object(ctl.os, "kill") as kill:
                    self.assertEqual(self.ctl("-s", "S1", "interrupt"), (0, "no running step\n"))
                kill.assert_not_called()

    def test_interrupt_unavailable_fails_and_sends_nothing(self):
        with open(runcli.step_pid_path(self.hold_dir), "w") as handle:
            handle.write("%d 1" % os.getpid())
        with mock.patch.object(ctl.os, "kill") as kill, helpers.interrupt_capability(False):
            result = run_cli(["ctl", "-s", "S1", "interrupt"], self.env)
        self.assertEqual(result, (2, "", "run-pi: error: step interrupt is unavailable on "
                                         "this platform; press Ctrl+C in the run pane\n"))
        kill.assert_not_called()

    def test_interrupt_race_with_an_ending_step(self):
        runcli.write_step_pid(self.hold_dir, os.getpid())
        with mock.patch.object(ctl.os, "kill", side_effect=ProcessLookupError):
            self.assertEqual(self.ctl("-s", "S1", "interrupt"), (0, "no running step\n"))
        self.assertNotEqual(self.ctl("-s", "S1", "interrupt", "x")[0], 0)
        self.assertNotEqual(self.ctl("-s", "nope", "interrupt")[0], 0)

    def test_cli_dispatch(self):
        code, out, _ = run_cli(["ctl", "-s", "S1", "sticky", "on"], self.env)
        self.assertEqual((code, out), (0, "sticky on\n"))
        self.assertIn("ctl -s S hold", run_cli(["--help"])[1])


class TmuxUiTest(unittest.TestCase):
    CTL = ["env", "RUN_PI_STATE_DIR=/st", "run-pi", "ctl", "-s", "S1"]

    def cmds(self, **over):
        settings = dict(defaults(), shell="off")
        settings.update(over)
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
        self.assertEqual(hold[sep + 1:], ["select-window", "-t", "run-pi-S1:run"])
        (help_,) = self.find(cmds, "bind-key", "h")
        self.assertEqual(help_[5:10], ["set-option", "@runpi_help", "1", "\\;",
                                       "display-popup"])
        self.assertEqual(help_[10], "-E")
        self.assertEqual(help_[11].count("ctl -s S1 help --popup --prefix C-b"), 1)
        self.assertEqual(help_[12:], ["\\;", "set-option", "-u", "@runpi_help"])
        (menu,) = self.find(cmds, "bind-key", "m")
        self.assertEqual(menu[5:7], ["run-shell", "-b"])
        self.assertIn("ctl -s S1 menu ", menu[7])
        self.assertIn("--ctl-cmd", menu[7])
        (goto,) = self.find(cmds, "bind-key", "g")
        self.assertIn("ctl -s S1 goto --tmux tmux", goto[7])
        (lock,) = self.find(cmds, "bind-key", "l")
        self.assertEqual(lock[5:7], ["run-shell", "-b"])
        self.assertIn("ctl -s S1 set lock toggle --tmux tmux 2>&1", lock[7])
        self.assertEqual(len(self.find(cmds, "bind-key")), 7)
        for key in ("F9", "F10"):
            self.assertEqual(self.find(cmds, "bind-key", key), [])
        (status,) = self.find(cmds, "set-option", "status-right")
        k = tmuxctl.PREFIX_KEY_MARK
        hint = "%sause %soto %snterrupt %sock %selp %senu %suit" % (
            k % "p", k % "g", k % "i", k % "l", k % "h", k % "m", k % "q")
        live = shlex.join(self.CTL + ["status", "--auto-start", "off", "--auto-end-bytes",
                                      "0", "--auto-reopen", "on", "--auto-max-steps", "0"])
        idle = helpers.resolve_conditions(helpers.wide_status(status[-1]),
                                          tmuxctl.hint_conditions().values(), False)
        self.assertEqual(idle, tmuxctl.WAITING_CARDS + tmuxctl.PREFIX_NAME_MARK % "Ctrl+b"
                         + " " + hint + " #(%s)" % live)
        options = [c[c.index("set-option") + 1:] for c in self.find(cmds, "set-option")]
        self.assertEqual([o for o in options if any(a.startswith("@") for a in o)], [])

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
                ["set-option", "status-left", " run-pi-S1 | "],
                ["set-option", "-wg", "window-status-format", tmuxctl.TAB_FORMAT],
                ["set-option", "-wg", "window-status-current-format", tmuxctl.CURRENT_TAB_FORMAT]):
            self.assertIn(expected, cmds)
        tabs = [c for c in cmds if c[1:] and c[-2].startswith("window-status-")
                and c[1] != "-g"]
        self.assertEqual(len(tabs), 4)
        for c in tabs:
            with self.subTest(option=c[2]):
                self.assertEqual(c[1], "-wg")
        self.assertEqual([c for c in cmds if c[0] == "bind-key"], [])

    def test_look_status_left_shows_label_and_session(self):
        for label, left, cells in (("run-pi", " run-pi-S1 | ", 13),
                                   ("my #agent %d", " my ##agent %%d-S1 | ", 19),
                                   ("caf\u00e9", " caf\u00e9-S1 | ", 11),
                                   ("\u65e5\u672c\u8a9e", " \u65e5\u672c\u8a9e-S1 | ", 13)):
            with self.subTest(label=label):
                opts = dict(c[-2:] for c in self.look(False, label=label))
                self.assertEqual((opts["status-left"], opts["status-left-length"]),
                                 (left, str(cells)))

    def test_look_bar_and_tab_styles_differ(self):
        cmds = [c[3:] for c in self.look(False)]
        opts = dict(c[-2:] for c in cmds)
        self.assertIn("bg=%s" % tmuxctl.BAR_BG, opts["status-style"])
        tabs = [dict(kv.split("=") for kv in style.split(",") if "=" in kv)["bg"]
                for style in (tmuxctl.TAB_STYLE, tmuxctl.CURRENT_TAB_STYLE)]
        bgs = [tmuxctl.BAR_BG] + tabs
        self.assertEqual(len(set(bgs)), 3)
        self.assertTrue(tmuxctl.CURRENT_TAB_STYLE.endswith(",bold"))
        for name, style in (("window-status-format", tmuxctl.TAB_STYLE),
                            ("window-status-current-format", tmuxctl.CURRENT_TAB_STYLE)):
            with self.subTest(option=name):
                # The tab style once: the state label inside it keeps that style.
                self.assertEqual(opts[name].count("#[%s]" % style.replace(",", " ")), 1)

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
        idle = helpers.resolve_conditions(helpers.wide_status(status[-1]),
                                          tmuxctl.hint_conditions().values(), False)
        self.assertIn(tmuxctl.PREFIX_NAME_MARK % "Ctrl+a" + " "
                      + tmuxctl.PREFIX_KEY_MARK % "x" + ":pause ", idle)
        self.assertIn(" | F6:menu #(", idle)
        self.assertNotIn("Ctrl+b", status[-1])
        (prefix,) = self.find(cmds, "set-option", "prefix")
        self.assertEqual(prefix[-1], "C-a")

    def menu_entries(self, state=None, **over):
        settings = dict(defaults(), **dict({"shell": "off"}, **over))
        argv = tmuxctl.Tmux("S1").menu_command(settings, self.CTL, state)
        items = argv[argv.index("run-pi") + 1:]
        return [items[i:i + 3] for i in range(0, len(items), 3)]

    def test_menu_entries_have_marks_and_explanations(self):
        entries = self.menu_entries({"hold_all": True, "auto_end": True})
        self.assertEqual([e[1] for e in entries],
                         ["p", "g", "i", "", "", "", "", "", "l", "", "h", "q"])
        for label, _, _ in entries:
            self.assertIn(" - ", label)
        marked = [e[0].startswith("\u2713 ") for e in entries]
        self.assertEqual(marked, [False, False, False, True, False, True, False, False, False,
                                  False, False, False])
        self.assertTrue(all(e[0].startswith("  ") for e, m in zip(entries, marked) if not m))
        self.assertIn("is <20KB", entries[5][0])
        entries = self.menu_entries(auto_end_bytes=500)
        self.assertIn("is <500B", entries[5][0])
        self.assertNotIn("\u2713", "".join(e[0] for e in entries))

    def test_menu_commands_never_write_to_a_pane(self):
        entries = self.menu_entries()
        for label, _, command in entries[:2] + entries[3:9]:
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
        self.assertIn(" hold --tmux tmux 2>&1", entries[0][2])
        self.assertNotIn("HOLD", entries[0][2])
        self.assertIn(" goto --tmux tmux 2>&1", entries[1][2])
        self.assertIn("sticky toggle", entries[3][2])
        self.assertIn(" set lock toggle --tmux tmux && ", entries[8][2])
        self.assertTrue(entries[9][2].startswith("display-popup -E -w 90% -h 90% "))
        self.assertIn("ctl -s S1 config --popup", entries[9][2])
        self.assertTrue(entries[10][2].startswith("set-option @runpi_help 1 ; "
                                                  "display-popup -E "))
        self.assertTrue(entries[10][2].endswith(" ; set-option -u @runpi_help"))
        self.assertIn("ctl -s S1 help --popup", entries[10][2])
        self.assertTrue(entries[11][2].startswith("confirm-before"))

    def assert_interrupt(self, argv):
        """confirm-before, then ctl interrupt (output captured), the run window, INTERRUPT."""
        self.assertEqual(argv[:3], ["confirm-before", "-p", tmuxctl.INTERRUPT_PROMPT])
        words = shlex.split(argv[3])
        self.assertEqual(words[:2], ["run-shell", "-b"])
        self.assertTrue(words[2].startswith(
            "out=$(env RUN_PI_STATE_DIR=/st run-pi ctl -s S1 interrupt 2>&1)"))
        self.assertIn("display-message -- \"$out\"", words[2])
        self.assertEqual(words[3:7], [";", "select-window", "-t", "run-pi-S1:run"])
        self.assertEqual(words[7:], [";", "display-message", "INTERRUPT"])
        self.assertEqual(len(argv), 4)

    def test_interrupt_binding_confirms_first(self):
        (key,) = self.find(self.cmds(), "bind-key", "i")
        self.assertNotEqual(key[4], "-n")
        self.assert_interrupt(key[5:])
        (chord,) = self.find(self.cmds(interrupt_key=None, interrupt_chord="M-i"),
                             "bind-key", "M-i")
        self.assertEqual(chord[4], "-n")
        self.assert_interrupt(chord[6:])
        self.assertEqual(self.find(self.cmds(interrupt_key=None), "bind-key", "i"), [])

    def test_interrupt_bindings_follow_the_capability(self):
        for available in (True, False):
            with self.subTest(available=available), helpers.interrupt_capability(available):
                cmds = self.cmds(interrupt_key="i", interrupt_chord="M-i")
                self.assertEqual(len(self.find(cmds, "bind-key", "i")), int(available))
                self.assertEqual(len(self.find(cmds, "bind-key", "M-i")), int(available))
                (status,) = self.find(cmds, "set-option", "status-right")
                self.assertEqual(status[5].count("nterrupt") > 0, available)

    def test_interrupt_menu_entry_confirms_first(self):
        (entry,) = [e for e in self.menu_entries() if "Interrupt" in e[0]]
        self.assertEqual(entry[:2], ["  Interrupt step - stop the running step", "i"])
        self.assert_interrupt(shlex.split(entry[2]))
        for key, shortcut in (("x", "x"), ("F7", ""), (None, "")):
            with self.subTest(key=key):
                (entry,) = [e for e in self.menu_entries(interrupt_key=key) if "Interrupt" in e[0]]
                self.assertEqual(entry[1], shortcut)

    def test_switches_reopen_the_menu(self):
        for label, _, command in self.menu_entries()[3:9]:
            with self.subTest(entry=label):
                inner = shlex.split(command)[2]
                first, second = inner.split(" && ")
                self.assertIn(" ctl -s S1 ", first)
                self.assertIn(" menu --prefix C-b ", second)
                self.assertIn("--auto-end-bytes 0", second)

    def test_focus_entry_passes_the_launch_value(self):
        (entry,) = [e for e in self.menu_entries({"focus": True}, focus="manual")
                    if "Auto-focus" in e[0]]
        self.assertTrue(entry[0].startswith("\u2713 Auto-focus - "))
        first, second = shlex.split(entry[2])[2].split(" && ")
        self.assertIn(" set focus toggle ", first)
        self.assertEqual(first.count(" --tmux "), 1)
        self.assertEqual((first.count("--focus manual"), second.count("--focus manual")), (1, 1))
        default = [e for e in self.menu_entries() if "Auto-focus" in e[0]][0][2]
        first, second = shlex.split(default)[2].split(" && ")
        self.assertEqual((first.count("--focus auto"), second.count("--focus auto")), (1, 1))

    def test_hidden_entries_are_not_in_the_menu(self):
        entries = self.menu_entries(menu_items=["auto_end", "quit"])
        self.assertEqual([e[1] for e in entries], ["", "q"])
        cmds = self.cmds(menu_items=["quit"])
        self.assertEqual(len(self.find(cmds, "bind-key")), 7)

    def test_hold_binding_output_is_captured(self):
        for key in ("p", "M-p"):
            cmds = self.cmds(hold_chord="M-p")
            (hold,) = self.find(cmds, "bind-key", key)
            shell = hold[hold.index("run-shell") + 2]
            with self.subTest(key=key):
                self.assertTrue(shell.startswith(
                    "out=$(env RUN_PI_STATE_DIR=/st run-pi ctl -s S1 hold --tmux tmux 2>&1)"))
                self.assertIn("display-message -- ", shell)
                self.assertNotIn("HOLD", hold)

    def test_chords_bind_without_prefix(self):
        cmds = self.cmds(hold_key=None, hold_chord="M-p")
        (hold,) = self.find(cmds, "bind-key", "M-p")
        self.assertEqual(hold[4], "-n")
        self.assertEqual(self.find(cmds, "bind-key", "p"), [])

    def test_help_popup_carries_effective_keys(self):
        cmds = self.cmds(hold_key="x", menu_key="y", prefix="C-a")
        (menu,) = self.find(cmds, "bind-key", "y")
        self.assertIn("--prefix C-a --hold-key x --goto-key g --help-key h --menu-key y", menu[7])
        cmds = self.cmds(hold_key=None)
        (menu,) = self.find(cmds, "bind-key", "m")
        self.assertIn("--hold-key none", " ".join(menu))
        (popup,) = [e[2] for e in self.menu_entries(hold_key="x", menu_key="y", prefix="C-a")
                    if "ctl -s S1 help" in e[2]]
        self.assertIn("--prefix C-a --hold-key x --goto-key g --help-key h --menu-key y", popup)

    def test_menu_flags_carry_the_shell_setting(self):
        for value in ("on", "off"):
            with self.subTest(shell=value):
                settings = dict(defaults(), shell=value)
                flags = ctl._flags(tmuxctl.Tmux("S1").menu_flags(settings, self.CTL),
                                   ctl.MENU_KEYS, ("tmux", "ctl_cmd", "panes"))
                self.assertEqual(flags["shell"], value)

    def test_help_file_reaches_help_popup_and_menu(self):
        self.assertEqual(sum(" ".join(c).count("--help-file") for c in self.cmds()), 0)
        cmds = self.cmds(help_file="/w/help.md")
        for key in ("h", "m"):
            with self.subTest(key=key):
                (bind,) = self.find(cmds, "bind-key", key)
                self.assertEqual(" ".join(bind).count("--help-file /w/help.md"), 1)
        (popup,) = [e[2] for e in self.menu_entries(help_file="/w/help.md")
                    if "ctl -s S1 help" in e[2]]
        self.assertEqual(popup.count("--help-file /w/help.md"), 1)
        settings = dict(defaults(), help_file="/w/help.md")
        flags = ctl._flags(tmuxctl.Tmux("S1").menu_flags(settings, self.CTL), ctl.MENU_KEYS,
                           ("tmux", "ctl_cmd", "panes"))
        self.assertEqual(flags["help_file"], "/w/help.md")

    def test_disabled_keys(self):
        cmds = self.cmds(hold_key=None, goto_key=None, help_key=None, menu_key=None,
                         quit_key=None, interrupt_key=None, lock_key=None, auto_start="clean",
                         auto_end_bytes=500, auto_reopen="on")
        self.assertEqual(self.find(cmds, "bind-key"), [])
        (status,) = self.find(cmds, "set-option", "status-right")
        live = shlex.join(self.CTL + ["status", "--auto-start", "clean", "--auto-end-bytes",
                                      "500", "--auto-reopen", "on", "--auto-max-steps", "0"])
        self.assertEqual(status[-1], tmuxctl.WAITING_CARDS + "#(%s)" % live)

    def test_quit_prompt_and_menu_binding_carry_the_label(self):
        (quit_,) = self.find(self.cmds(), "bind-key", "q")
        self.assertEqual(quit_[7], "Quit run-pi and stop the agent? (y/n)")
        cmds = self.cmds(label="my #agent 5%")
        (quit_,) = self.find(cmds, "bind-key", "q")
        self.assertEqual(quit_[7], "Quit my ##agent 5%% and stop the agent? (y/n)")
        self.assertEqual(quit_[-1], "kill-session -t run-pi-S1")
        (menu,) = self.find(cmds, "bind-key", "m")
        self.assertEqual(menu[-1].count("--label 'my ##agent 5%'"), 1)

    def test_custom_keys(self):
        cmds = self.cmds(hold_key="C-h", menu_key=None, help_key=None)
        self.assertEqual(len(self.find(cmds, "bind-key", "C-h")), 1)
        self.assertEqual(len(self.find(cmds, "bind-key")), 5)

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

    def test_prefix_leaves_tab_styles_unchanged(self):
        cmds = [c[3:] for c in tmuxctl.Tmux("S1").look_commands(dict(defaults()))]
        opts = {c[-2]: c[-1] for c in cmds}
        for name in ("window-status-style", "window-status-current-style"):
            with self.subTest(option=name):
                self.assertNotIn("client_prefix", opts[name])
        self.assertEqual(opts["window-status-style"], "default")
        self.assertEqual(opts["window-status-current-style"], "default")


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

    def calls(self):
        with open(os.path.join(self.tmp, "tmux.log")) as handle:
            return [json.loads(line) for line in handle]

    def opened(self):
        return [c for c in self.calls() if "display-menu" in c][-1]

    def labels(self):
        argv = self.opened()
        items = argv[argv.index("run-pi") + 1:]
        return items[::3]

    def test_menu_title_uses_the_label_and_keeps_the_server(self):
        code, _ = self.ctl("-s", "S1", "menu", "--label", "my #agent", *self.flags)
        self.assertEqual(code, 0)
        self.assertEqual(self.opened()[:5], ["-L", "run-pi-S1", "display-menu", "-T",
                                             "my ##agent"])
        code, _ = self.ctl("-s", "S1", "menu", "--label", "", *self.flags)
        self.assertEqual(code, 2)

    def test_menu_is_marked_while_open(self):
        self.assertEqual(self.ctl("-s", "S1", "menu", *self.flags)[0], 0)
        calls = self.calls()
        self.assertEqual([c[2:] for c in (calls[0], calls[-1])],
                         [["set-option", "-t", "run-pi-S1", "@runpi_menu", "1"],
                          ["set-option", "-u", "-t", "run-pi-S1", "@runpi_menu"]])
        self.assertEqual([c[2] for c in calls].count("display-menu"), 1)
        self.assertEqual([c[2] for c in calls].index("display-menu"), len(calls) - 2)

    def test_menu_mark_is_cleared_when_the_menu_fails(self):
        marks = []
        with mock.patch.object(tmuxctl.Tmux, "execute", side_effect=tmuxctl.TmuxError("x")), \
                mock.patch.object(tmuxctl.Tmux, "mark_menu", side_effect=marks.append):
            with self.assertRaises(tmuxctl.TmuxError):
                ctl.show_menu("S1", defaults(), self.hold_dir, self.stub, ["run-pi", "ctl"],
                              self.env)
        self.assertEqual(marks, [True, False])

    def test_menu_shows_live_state(self):
        self.assertEqual(self.ctl("-s", "S1", "menu", *self.flags)[0], 0)
        self.assertEqual(self.opened()[:3], ["-L", "run-pi-S1", "display-menu"])
        marks = [label.startswith("\u2713") for label in self.labels()]
        self.assertEqual(marks, [False] * 5 + [True] * 3 + [False] * 5)
        self.ctl("-s", "S1", "hold")
        self.ctl("-s", "S1", "sticky", "on")
        self.ctl("-s", "S1", "set", "auto_end", "on")
        self.ctl("-s", "S1", "set", "auto_reopen", "on")
        self.ctl("-s", "S1", "menu", *self.flags)
        marks = [label.startswith("\u2713") for label in self.labels()]
        self.assertEqual(marks, [True, False, False, True, False, True, True, True, False, False,
                                 False, False, False])
        self.assertIn("is <700B", self.labels()[5])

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

    def test_focus_switch_is_live_per_session(self):
        before = self.read(self.cfg)
        stub = helpers.make_stub_tmux(self.tmp)
        self.assertEqual(self.ctl("-s", "S1", "set", "focus", "--focus", "manual",
                                  "--tmux", stub), (0, "focus on\n"))
        self.assertEqual(self.ctl("-s", "S1", "set", "focus", "--tmux", stub,
                                  "--panes", "%3,%4"), (0, "focus off\n"))
        launch = defaults()
        self.assertEqual(runcli.effective_settings(launch, self.hold_dir)["focus"], "manual")
        self.assertEqual(self.ctl("-s", "S1", "set", "focus", "--tmux", stub),
                         (0, "focus on\n"))
        option = ["-t", "run-pi-S1", "@runpi_manual"]
        self.assertEqual(self.lock_calls(), [
            ["-L", "run-pi-S1", "set-option", "-u"] + option,
            ["-L", "run-pi-S1", "set-option"] + option + ["1"],
            ["-L", "run-pi-S1", "set-option", "-u"] + option])
        self.ctl("-s", "S1", "menu", "--focus", "manual", *self.flags)
        self.assertTrue(self.labels()[7].startswith("\u2713 Auto-focus"))
        self.assertEqual(self.ctl("-s", "S1", "set", "focus", "off", "--tmux", stub),
                         (0, "focus off\n"))
        self.assertEqual(runcli.effective_settings(launch, self.hold_dir)["focus"], "manual")
        self.assertEqual(self.read(self.cfg), before)

    def lock_calls(self):
        with open(os.path.join(self.tmp, "tmux.log")) as handle:
            return [json.loads(line) for line in handle]

    def test_lock_is_a_session_option_until_turned_off(self):
        stub = helpers.make_stub_tmux(self.tmp, tty="run")
        self.assertEqual(self.ctl("-s", "S1", "set", "lock", "--tmux", stub), (0, "lock on\n"))
        self.assertIsNotNone(runcli.read_lock(self.hold_dir))
        (mark,) = self.lock_calls()
        self.assertEqual(mark, ["-L", "run-pi-S1", "set-option", "-t", "run-pi-S1",
                                "@runpi_lock", "1"])
        stub = helpers.make_stub_tmux(self.tmp, tty="agent")
        self.assertEqual(self.ctl("-s", "S1", "set", "lock", "on", "--tmux", stub),
                         (0, "lock on\n"))
        self.assertEqual(len(self.lock_calls()), 1)
        self.assertIsNotNone(runcli.read_lock(self.hold_dir))
        self.ctl("-s", "S1", "menu", *self.flags)
        self.assertTrue(self.labels()[8].startswith("\u2713 Lock focus - "))
        self.assertEqual(self.ctl("-s", "S1", "set", "lock", "--tmux", stub), (0, "lock off\n"))
        self.assertIsNone(runcli.read_lock(self.hold_dir))
        self.assertEqual(self.lock_calls()[-1], ["-L", "run-pi-S1", "set-option", "-u",
                                                 "-t", "run-pi-S1", "@runpi_lock"])
        self.assertEqual(self.ctl("-s", "S1", "set", "lock", "off", "--tmux", stub),
                         (0, "lock off\n"))

    def test_lock_in_split_sets_the_same_session_option(self):
        stub = helpers.make_stub_tmux(self.tmp, tty="agent")
        flags = ["--tmux", stub, "--panes", "%3,%4"]
        self.assertEqual(self.ctl("-s", "S1", "set", "lock", "on", *flags), (0, "lock on\n"))
        (mark,) = self.lock_calls()
        self.assertEqual(mark[2:], ["set-option", "-t", "run-pi-S1", "@runpi_lock", "1"])
        self.assertEqual(self.ctl("-s", "S1", "set", "lock", *flags), (0, "lock off\n"))
        self.assertEqual(self.lock_calls()[-1][2:],
                         ["set-option", "-u", "-t", "run-pi-S1", "@runpi_lock"])

    def test_lock_rejects_setting_flags(self):
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(self.ctl("-s", "S1", "set", "lock", "--focus", "auto")[0], 2)
        self.assertIn("accepted flags: --panes, --tmux", err.getvalue())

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
        self.assertEqual(set(protocol.ALLOWED_KEYS), {"run", "done", "state", "resume"})
        self.assertEqual(protocol.ALLOWED_KEYS["resume"], {"action", "token"})
        self.assertEqual(protocol.STATES, ("working", "reply", "idle"))
        for action in ("hold", "sticky", "settings", "config", "set"):
            with self.subTest(action=action):
                with self.assertRaises(protocol.ProtocolError):
                    protocol.parse_request(
                        ('{"action": "%s", "token": "t"}' % action).encode(), "S1")


class CtlHelpTest(unittest.TestCase):
    def test_help_is_compact_and_lists_every_binding(self):
        settings = defaults()
        lines = ctl.ctl_help_text(settings).splitlines()
        self.assertLessEqual(len(lines), 30)
        self.assertLessEqual(max(len(line) for line in lines), 80)
        for action, key_name, _ in config.BINDINGS:
            with self.subTest(action=action):
                key = tmuxctl.readable_key(settings[key_name])
                row = "  %s %s:" % (key, ctl.HELP_DESCR[action].split(":")[0])
                self.assertEqual(sum(line.startswith(row) for line in lines), 1)

    def test_help_lists_interrupt_only_when_available(self):
        settings = dict(defaults(), interrupt_chord="M-i")
        for available in (True, False):
            with self.subTest(available=available), helpers.interrupt_capability(available):
                text = ctl.ctl_help_text(settings)
                self.assertEqual(text.count(" interrupt: "), 2 if available else 0)

    def test_help_drops_reference_text(self):
        text = ctl.ctl_help_text(defaults())
        for gone in ("hold_chord", "bell_confirm", "auto-end:", "Auto-focus", "third tab",
                     "status line"):
            with self.subTest(gone=gone):
                self.assertEqual(text.count(gone), 0)
        self.assertEqual(text.count("[running]"), 1)
        self.assertEqual(text.splitlines()[-1],
                         "Settings, layouts and tabs: see README and run-pi --help")

    def test_help_lists_set_chords_only(self):
        settings = dict(defaults(), zoom_chord="M-z", hold_key=None)
        doc = ctl.ctl_help_doc(settings)
        keys = [key for kind, _, key in doc if kind == "row"]
        self.assertEqual(keys.count("disabled"), 1)
        self.assertEqual(keys[-1], "Alt+z")
        self.assertEqual(len(keys), len(config.BINDINGS) + 1)

    def test_help_doc_marks_headings_and_key_rows(self):
        doc = ctl.ctl_help_doc(defaults())
        headings = [line for kind, line, _ in doc if kind == "heading"]
        self.assertEqual(headings, ["Keys: press the prefix (Ctrl+b), release, then the key",
                                    "States", "Highlights", "More"])
        keys = [key for kind, _, key in doc if kind == "row"]
        self.assertEqual(keys[:3], ["p", "g", "i"])


class SettingsViewTest(CtlCase):
    def rows(self, text):
        """KEY -> (source, value) from a settings report."""
        rows = [line.split(None, 2) for line in text.splitlines()[3:]]
        return {r[0]: (r[1], r[2]) for r in rows}

    def test_config_shows_flag_config_default_and_session_sources(self):
        with open(self.env["RUN_PI_CONFIG"], "a", encoding="utf-8") as handle:
            handle.write("thinking = low\n")
        self.assertEqual(self.ctl("-s", "S1", "set", "auto_start", "on")[0], 0)
        code, text = self.ctl("-s", "S1", "config", "--model", "m")
        self.assertEqual(code, 0)
        rows = self.rows(text)
        self.assertEqual(list(rows), list(config.SCHEMA))
        self.assertEqual(rows["model"], ("flag", "m"))
        self.assertEqual(rows["thinking"], ("config", "low"))
        self.assertEqual(rows["auto_start"], ("session", "clean"))
        self.assertEqual(rows["layout"], ("default", "auto"))

    def test_config_shows_label_with_its_source(self):
        for argv, row in (([], ("default", "run-pi")), (["--label", "X"], ("flag", "X"))):
            with self.subTest(argv=argv):
                code, text = self.ctl("-s", "S1", "config", *argv)
                rows = {r[0]: tuple(r[1:])
                        for r in (line.split(None, 2) for line in text.splitlines()[3:])}
                self.assertEqual((code, rows["label"]), (0, row))

    def test_config_shows_help_file_with_its_source(self):
        path = os.path.join(self.tmp, "help.md")
        for argv, row in (([], ("default", "none")), (["--help-file", path], ("flag", path))):
            with self.subTest(argv=argv):
                code, text = self.ctl("-s", "S1", "config", *argv)
                self.assertEqual((code, self.rows(text)["help_file"]), (0, row))

    def test_config_without_running_state_has_no_session_source(self):
        code, text = self.ctl("-s", "S2", "config")
        self.assertEqual(code, 0)
        self.assertEqual({s for s, _ in self.rows(text).values()}, {"default"})

    def test_popup_flag_to_a_pipe_prints_plain_text(self):
        for cmd in ("help", "config"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.ctl("-s", "S1", cmd, "--popup"), self.ctl("-s", "S1", cmd))
                self.assertEqual(self.ctl("-s", "S1", cmd, "--popup", "--popup")[0], 2)

    def test_config_rejects_unknown_flags(self):
        self.assertEqual(self.ctl("-s", "S1", "config", "--bogus", "1")[0], 2)

    def test_menu_entry_passes_only_launch_flags(self):
        settings = config.load_settings(self.env, {"model": "m", "extensions": "/a.js\n/b.js"})
        (entry,) = [e for e in tmuxctl.Tmux("S1").menu_command(settings, ["ctl"])
                    if "ctl config" in e]
        inner = shlex.split(shlex.split(entry)[-1])
        self.assertEqual(inner, ["ctl", "config", "--popup", "--model", "m",
                                 "--extensions", "/a.js,/b.js"])
        code, text = self.ctl("-s", "S1", *inner[1:])
        self.assertEqual(code, 0)
        rows = self.rows(text)
        self.assertEqual(rows["extensions"], ("flag", "/a.js,/b.js"))
        self.assertEqual(rows["auto_start"], ("default", "off"))


if __name__ == "__main__":
    unittest.main()
