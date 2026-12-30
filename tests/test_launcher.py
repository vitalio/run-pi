import contextlib
import io
import json
import os
import shlex
import shutil
import stat
import sys
import tempfile
import unittest
from unittest import mock

from helpers import TmpDirCase, make_fake_run, split_batch
import launcher
from config import defaults
from launcher import LauncherError
from runcli import RunCancelled, RunError, effective_settings, write_option

FAKE_TMUX = '''#!%(py)s
import json, os, shlex, subprocess, sys
a = sys.argv[1:]
if a == ["-V"]:
    print(os.environ.get("FAKE_TMUX_VERSION", "tmux 3.5a"))
    sys.exit(0)
cmd = a[2:]
if "new-session" in cmd:
    cmd = cmd[cmd.index("new-session"):]
entry = {"argv": a, "has_tmux_env": "TMUX" in os.environ,
         "env": {k: v for k, v in os.environ.items() if k.startswith("RUN_PI_")}}
if cmd[0] in ("new-window", "split-window") and "--serve-pane" in cmd[-1]:
    path = shlex.split(cmd[-1].split(";")[0])[-1]
    with open(path) as f:
        entry["handoff"] = json.load(f)
    entry["handoff_mode"] = oct(os.stat(path).st_mode & 0o777)
with open(os.environ["FAKE_TMUX_LOG"], "a") as f:
    f.write(json.dumps(entry) + "\\n")
if os.environ.get("FAKE_TMUX_FAIL_CMD") in cmd:
    print("unknown option: x", file=sys.stderr)
    sys.exit(1)
if cmd[0] == "new-session":
    if os.environ.get("FAKE_TMUX_MARK"):
        open(os.environ["FAKE_TMUX_MARK"], "w").close()
    if os.environ.get("FAKE_TMUX_FAIL"):
        print("duplicate session: x", file=sys.stderr)
        sys.exit(1)
    subprocess.run(["sh", "-c", cmd[-1]], check=False, stdin=subprocess.DEVNULL)
if cmd[:2] == ["new-window", "-d"] and cmd[4:6] in (["-n", "shell"], ["-n", "collapsed"]):
    subprocess.run(["sh", "-c", cmd[-1]], check=False, stdin=subprocess.DEVNULL)
if "-P" in cmd:
    print({"split-window": "%%1", "new-window": "%%2"}.get(cmd[0], "%%0"))
'''

WRAPPER = '''#!%(py)s
import json, os, sys
with open(os.environ["WRAPPER_LOG"], "w") as f:
    json.dump({"argv": sys.argv[1:], "env": {k: v for k, v in os.environ.items()
                                             if k.startswith("RUN_PI_")}}, f)
'''


def make_script(path, template):
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(template % {"py": sys.executable})
    os.chmod(path, 0o755)
    return path


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def read_json(path):
    return json.loads(read(path))


SHELL = '''#!%(py)s
import json, os
with open(os.environ["SHELL_LOG"], "w") as f:
    json.dump(dict(os.environ), f)
'''

REAL_OPEN_TTY = launcher.open_tty


class LauncherCase(TmpDirCase):
    def setUp(self):
        super().setUp()
        self.state = os.path.join(self.tmp, "state")
        self.run_bin = make_fake_run(self.tmp)
        self.tmux = make_script(os.path.join(self.tmp, "tmux"), FAKE_TMUX)
        self.tmux_log = os.path.join(self.tmp, "tmux.log")
        self.pi = make_script(os.path.join(self.tmp, "pi"), WRAPPER)
        self.env = {"PATH": os.environ["PATH"], "FAKE_RUN_LOG": os.path.join(self.tmp, "run.log"),
                    "FAKE_TMUX_LOG": self.tmux_log, "TMUX": "/tmp/outer,1,0",
                    "RUN_PI_MODEL": "stale", "WRAPPER_LOG": os.path.join(self.tmp, "w.json")}
        self.settings = defaults()
        self.settings.update(state_dir=self.state, config_path="x", shell="off")
        self.tty = None
        patcher = mock.patch.object(launcher, "open_tty", side_effect=self.fake_tty)
        self.open_tty = patcher.start()
        self.addCleanup(patcher.stop)

    def fake_tty(self):
        self.tty = open(os.devnull, "rb")
        return self.tty

    def launch(self, cmd=None, **kw):
        with contextlib.redirect_stdout(io.StringIO()):
            return launcher.launch(self.settings, "S1", cmd, self.env, run_bin=self.run_bin,
                                   pi_bin=self.pi, tmux_bin=self.tmux, serve_argv=["serve"],
                                   **kw)

    def invocations(self):
        """One entry per tmux process (a batch is one entry)."""
        with open(self.tmux_log, encoding="utf-8") as handle:
            return [json.loads(line) for line in handle]

    def log(self):
        """One entry per tmux command: batches are split back."""
        return [dict(e, argv=argv) for e in self.invocations()
                for argv in split_batch(e["argv"])]

    def layout(self):
        return launcher.Layout(self.settings, "S1")


class PrepareTest(LauncherCase):
    def test_dirs_files_and_bridge(self):
        ext = os.path.join(self.tmp, "budget.js")
        with open(ext, "w") as handle:
            handle.write("// budget\n")
        self.settings["extensions"] = [ext]
        self.assertEqual(self.launch(), 0)
        lay = self.layout()
        mode = lambda p: stat.S_IMODE(os.stat(p).st_mode)  # noqa: E731
        for d in (lay.base, lay.ro, lay.rw, lay.hold, lay.work, lay.history, lay.ext_dir):
            with self.subTest(dir=d):
                self.assertEqual(mode(d), 0o700)
        copy = os.path.join(lay.ext_dir, "01-budget.js")
        for f in (lay.system, lay.user, lay.ext_file, lay.bridge, copy):
            with self.subTest(file=f):
                self.assertEqual(mode(f), 0o400)
        self.assertEqual(read(lay.system), "text\n")
        self.assertEqual(read(copy), "// budget\n")
        self.assertEqual(read(lay.ext_file), launcher.ext_source())
        bridge = read_json(lay.bridge)
        self.assertEqual(set(bridge), {"socket", "session", "token"})
        self.assertEqual((bridge["session"], bridge["socket"]),
                         ("S1", "../rw/run-pi.sock"))
        self.assertEqual(os.path.normpath(os.path.join(lay.ro, bridge["socket"])),
                         lay.socket)
        self.assertEqual(len(bridge["token"]), 64)

    def test_second_start_rewrites_ro(self):
        self.launch()
        self.launch()
        self.assertEqual(stat.S_IMODE(os.stat(self.layout().system).st_mode), 0o400)

    def test_first_launch_has_no_overrides(self):
        self.assertEqual(self.launch(), 0)
        hold = self.layout().hold
        self.assertEqual(effective_settings(self.settings, hold), self.settings)

    def test_relaunch_drops_stale_overrides(self):
        self.settings.update(focus="auto", auto_start="off")
        self.launch()
        hold = self.layout().hold
        write_option(hold, "focus", "manual")
        write_option(hold, "auto_start", "clean")
        write_option(hold, "auto_end_bytes", 5000)
        with open(os.path.join(hold, "sticky"), "w"):
            pass
        other = launcher.Layout(self.settings, "S2").hold
        os.makedirs(other)
        write_option(other, "focus", "manual")
        self.assertEqual(self.launch(), 0)
        self.assertEqual(effective_settings(self.settings, hold), self.settings)
        self.assertEqual(os.listdir(hold), ["sticky"])
        self.assertEqual(os.listdir(other), ["opt-focus"])

    def test_bad_inputs_leave_state_untouched(self):
        self.settings["extensions"] = [os.path.join(self.tmp, "missing.js")]
        with self.assertRaises(LauncherError):
            self.launch()
        with self.assertRaises(LauncherError):
            launcher.Layout(self.settings, "../x")
        self.assertFalse(os.path.exists(self.state))


class LaunchTest(LauncherCase):
    def test_default_runner_and_env_contract(self):
        self.settings.update(model="m1", thinking="high")
        self.assertEqual(self.launch(), 0)
        lay = self.layout()
        entries = self.log()
        session = entries[0]
        self.assertFalse(session["has_tmux_env"])
        self.assertEqual(session["argv"][:2], ["-L", "run-pi-S1"])
        env = session["env"]
        self.assertEqual(env["RUN_PI_SESSION"], "S1")
        self.assertEqual(env["RUN_PI_RO_DIR"], lay.ro)
        self.assertEqual(env["RUN_PI_RW_DIR"], lay.rw)
        self.assertEqual(env["RUN_PI_SOCKET"], lay.socket)
        self.assertEqual(env["RUN_PI_SYSTEM_FILE"], lay.system)
        self.assertEqual(env["RUN_PI_USER_FILE"], lay.user)
        self.assertEqual(env["RUN_PI_EXT_FILE"], lay.ext_file)
        self.assertEqual((env["RUN_PI_MODEL"], env["RUN_PI_THINKING"]), ("m1", "high"))
        self.assertEqual((env["RUN_PI_SESSION_DIR"], env["RUN_PI_RESUME"]), (lay.history, "0"))
        shell = session["argv"][-1]
        runner = shlex.split(shell.split(";")[0])
        self.assertEqual(runner[:5], [self.pi, "--no-builtin-tools", "--no-extensions",
                                      "-e", lay.ext_file])
        self.assertIn("--model", runner)
        self.assertEqual(runner[-1], "@" + lay.user)
        self.assertNotIn("--continue", runner)
        self.assertEqual(sum("kill-session" in e["argv"] for e in entries), 1)

    def test_agent_window_is_selected_after_start(self):
        self.assertEqual(self.launch(), 0)
        cmds = [e["argv"][2:] for e in self.log()]
        names = [c[0] if c[0] != "start-server" else "new-session" for c in cmds]
        new_run = names.index("new-window")
        self.assertIn("-d", cmds[new_run])
        select = [i for i, c in enumerate(cmds) if c[0] == "select-window"]
        self.assertEqual(len(select), 1)
        self.assertGreater(select[0], new_run)
        self.assertEqual(cmds[select[0]][-1], "run-pi-S1:agent")

    def test_resume_uses_continue(self):
        os.makedirs(self.layout().history)
        open(os.path.join(self.layout().history, "h.jsonl"), "w").close()
        self.launch()
        entry = self.log()[0]
        self.assertEqual(entry["env"]["RUN_PI_RESUME"], "1")
        runner = shlex.split(entry["argv"][-1].split(";")[0])
        self.assertIn("--continue", runner)
        self.assertFalse(any(a.startswith("@") for a in runner))

    def test_handoff_holds_token_and_is_removed(self):
        self.launch()
        handoff = [e for e in self.log() if "handoff" in e][0]
        self.assertEqual(handoff["handoff_mode"], "0o600")
        token = read_json(self.layout().bridge)["token"]
        self.assertEqual(handoff["handoff"]["token"], token)
        self.assertFalse(os.path.exists(self.layout().handoff))
        self.assertNotIn(token, read(self.tmux_log).replace(handoff["handoff"]["token"], ""))
        self.assertEqual(shlex.split(handoff["argv"][-1].split(";")[0])[-2:],
                         ["--serve-pane", self.layout().handoff])

    def test_double_dash_runs_wrapper_with_env_only(self):
        wrapper = make_script(os.path.join(self.tmp, "wrap"), WRAPPER)
        self.assertEqual(self.launch([wrapper, "--flag", "a b"]), 0)
        seen = read_json(self.env["WRAPPER_LOG"])
        self.assertEqual(seen["argv"], ["--flag", "a b"])
        self.assertEqual(seen["env"]["RUN_PI_SESSION"], "S1")
        self.assertEqual(seen["env"]["RUN_PI_RESUME"], "0")
        self.assertNotIn("RUN_PI_MODEL", seen["env"])
        self.assertTrue(os.path.isfile(self.layout().system))

    def key_argvs(self):
        return [e["argv"][2:] for e in self.log()
                if e["argv"][2] == "set-option" and "-s" in e["argv"][3]
                or e["argv"][2:4] == ["set-option", "-as"]]

    def test_extended_keys_with_csi_u(self):
        self.assertEqual(self.launch(), 0)
        name = "run-pi-S1"
        self.assertEqual(self.key_argvs(), [
            ["set-option", "-s", "extended-keys", "on"],
            ["set-option", "-as", "terminal-features", "xterm*:extkeys"],
            ["set-option", "-s", "extended-keys-format", "csi-u"]])
        self.assertTrue(all(e["argv"][:2] == ["-L", name] for e in self.log()))

    def test_extended_keys_on_old_tmux_skip_csi_u(self):
        for ver in ("tmux 3.4", "tmux 2.9a", "tmux master", ""):
            with self.subTest(ver=ver):
                if os.path.exists(self.tmux_log):
                    os.unlink(self.tmux_log)
                self.env["FAKE_TMUX_VERSION"] = ver
                shutil.rmtree(self.state, ignore_errors=True)
                self.assertEqual(self.launch(), 0)
                self.assertEqual(self.key_argvs(), [
                    ["set-option", "-s", "extended-keys", "on"],
                    ["set-option", "-as", "terminal-features", "xterm*:extkeys"]])

    def test_launch_uses_constant_tmux_invocations(self):
        for kind in ("tabs", "split"):
            with self.subTest(layout=kind):
                if os.path.exists(self.tmux_log):
                    os.unlink(self.tmux_log)
                shutil.rmtree(self.state, ignore_errors=True)
                self.settings["layout"] = kind
                self.assertEqual(self.launch(), 0)
                # kill-session comes from the agent pane shell, not the launcher.
                calls = [e["argv"][2:] for e in self.invocations()
                         if e["argv"][2] != "kill-session"]
                # The plan is batched; a long one takes a few invocations, each short
                # enough for tmux (it refuses a command line above about 16 KB).
                self.assertLessEqual(len(calls), 7)
                for call in calls:
                    self.assertLess(sum(len(x.encode("utf-8")) + 1 for x in call), 16000)
                self.assertEqual(calls[-1][0], "attach-session")
                self.assertGreater(len(self.log()), 10)

    def test_batched_launch_runs_the_dry_run_plan(self):
        self.settings["layout"] = "tabs"
        plan = io.StringIO()
        self.assertEqual(self.launch(dry_run=True, out=plan), 0)
        self.assertEqual(self.launch(), 0)
        planned = plan.getvalue().split("tmux:\n", 1)[1].splitlines()
        self.assertEqual(planned, ["  " + shlex.join([self.tmux] + e["argv"])
                                   for e in self.log() if e["argv"][2] != "kill-session"])

    def test_failing_batched_command_aborts_launch(self):
        self.env["FAKE_TMUX_FAIL_CMD"] = "bind-key"
        with self.assertRaisesRegex(LauncherError, "^tmux: unknown option: x$"):
            self.launch()
        self.assertEqual([e for e in self.log() if "attach-session" in e["argv"]], [])
        self.assertFalse(os.path.exists(self.layout().handoff))

    def test_tmux_failure_is_short_error(self):
        self.env["FAKE_TMUX_FAIL"] = "1"
        with self.assertRaises(LauncherError) as ctx:
            self.launch()
        self.assertEqual(str(ctx.exception), "tmux: duplicate session: x")
        self.assertFalse(os.path.exists(self.layout().handoff))

    def test_missing_executables(self):
        missing = ({"tmux_bin": "/nonexistent/tmux"}, {"pi_bin": "/nonexistent/pi"},
                   {"run_bin": "/nonexistent/run"}, {"cmd": ["/nonexistent/wrap"]},
                   {"pi_bin": "/nonexistent/pi", "dry_run": True},
                   {"run_bin": "/nonexistent/run", "dry_run": True})
        for kw in missing:
            with self.subTest(kw=kw):
                args = dict(run_bin=self.run_bin, pi_bin=self.pi, tmux_bin=self.tmux,
                            serve_argv=["serve"], out=io.StringIO())
                args.update(kw)
                cmd = args.pop("cmd", None)
                with self.assertRaisesRegex(LauncherError,
                                            "^cannot find executable: /nonexistent/"):
                    launcher.launch(self.settings, "S1", cmd, self.env, **args)
                self.assertEqual(args["out"].getvalue(), "")
        self.assertFalse(os.path.exists(self.tmux_log))
        self.assertFalse(os.path.exists(self.state))


class DryRunTest(LauncherCase):
    def test_prints_plan_without_side_effects(self):
        out = io.StringIO()
        self.settings["extensions"] = []
        code = launcher.launch(self.settings, "S1", None, self.env, dry_run=True,
                               run_bin=self.run_bin, pi_bin=self.pi, tmux_bin="tmux",
                               serve_argv=["serve"], out=out)
        text = out.getvalue()
        self.assertEqual(code, 0)
        for part in ("RUN_PI_SESSION=S1", "--no-extensions", "new-session", "new-window",
                     "attach-session", "--serve-pane"):
            with self.subTest(part=part):
                self.assertEqual(text.count(part) >= 1, True)
        self.assertIn("set-option -s extended-keys on", text)
        self.assertIn("set-option -as terminal-features 'xterm*:extkeys'", text)
        self.assertNotIn("token", text)
        self.assertFalse(os.path.exists(self.state))
        self.assertFalse(os.path.exists(self.tmux_log))

    def test_dry_run_prints_prefix_bindings(self):
        out = io.StringIO()
        self.settings.update(extensions=[], prefix="C-a", hold_chord="F6")
        launcher.launch(self.settings, "S1", None, self.env, dry_run=True,
                        run_bin=self.run_bin, pi_bin=self.pi, tmux_bin="tmux",
                        serve_argv=["serve"], out=out)
        text = out.getvalue()
        self.assertIn("set-option prefix C-a", text)
        self.assertEqual(text.count("bind-key p "), 1)
        self.assertEqual(text.count("bind-key h "), 1)
        self.assertEqual(text.count("bind-key m "), 1)
        self.assertEqual(text.count("bind-key -n F6 "), 1)
        self.assertNotIn("bind-key -n F9", text)

    def test_dry_run_validates_extensions(self):
        self.settings["extensions"] = [os.path.join(self.tmp, "nope.js")]
        with self.assertRaisesRegex(LauncherError, "^extension not found: "):
            launcher.launch(self.settings, "S1", None, self.env, dry_run=True,
                            run_bin=self.run_bin, pi_bin=self.pi)


class ResolvedBinariesTest(LauncherCase):
    """`run` and the runner are resolved once on the caller PATH and passed on by path."""

    def bin_dir(self, name):
        path = os.path.join(self.tmp, name)
        os.mkdir(path)
        return path

    def test_broker_calls_launch_run_even_with_other_window_path(self):
        first, second = self.bin_dir("a"), self.bin_dir("b")
        early = make_fake_run(first)
        make_script(os.path.join(second, "run"), "#!/bin/sh\nexit 3\n")
        self.env["PATH"] = os.pathsep.join([first, second, self.env["PATH"]])
        self.run_bin = "run"
        self.assertEqual(self.launch(), 0)
        (entry,) = [e for e in self.log() if "handoff" in e]
        self.assertEqual(entry["handoff"]["run"], early)
        path = self.layout().handoff
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(entry["handoff"], handle)
        window_env = dict(self.env, PATH=second)
        with mock.patch.object(launcher, "Broker") as broker, \
                mock.patch.object(launcher.signal, "signal"), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(launcher.serve_pane(path, window_env), 0)
        runcli = broker.call_args.args[3]
        self.assertEqual(runcli.run_bin, early)
        self.assertEqual(runcli.show("S1", "system").strip(), "text")

    def test_agent_window_starts_runner_by_absolute_path(self):
        bindir = self.bin_dir("bin")
        pi = make_script(os.path.join(bindir, "pi"), WRAPPER)
        wrap = make_script(os.path.join(bindir, "wrap"), WRAPPER)
        self.env["PATH"] = os.pathsep.join([bindir, self.env["PATH"]])
        for cmd, expected in ((None, pi), (["wrap", "-x"], wrap)):
            with self.subTest(cmd=cmd):
                if os.path.exists(self.tmux_log):
                    os.unlink(self.tmux_log)
                with contextlib.redirect_stdout(io.StringIO()):
                    code = launcher.launch(self.settings, "S1", cmd, self.env,
                                           run_bin=self.run_bin, pi_bin="pi",
                                           tmux_bin=self.tmux, serve_argv=["serve"])
                self.assertEqual(code, 0)
                entries = self.log()
                servers = {tuple(e["argv"][:2]) for e in entries}
                self.assertEqual(servers, {("-L", "run-pi-S1")})
                runner = shlex.split(entries[0]["argv"][-1].split(";")[0])
                self.assertEqual(runner[0], expected)

    def test_dry_run_shows_resolved_binaries_and_window_path(self):
        bindir = self.bin_dir("bin")
        pi = make_script(os.path.join(bindir, "pi"), WRAPPER)
        run = make_fake_run(bindir)
        self.env["PATH"] = bindir
        self.settings["extensions"] = []
        out = io.StringIO()
        launcher.launch(self.settings, "S1", None, self.env, dry_run=True, pi_bin="pi",
                        tmux_bin="tmux", serve_argv=["serve"], out=out)
        lines = out.getvalue().splitlines()
        self.assertEqual(lines.count("run: " + shlex.quote(run)), 1)
        self.assertEqual(sum(line.startswith("runner: %s " % shlex.quote(pi))
                             for line in lines), 1)
        self.assertEqual([line for line in lines if line.startswith("path: ")],
                         ["path: " + shlex.quote(bindir)])
        tmux_lines = [line for line in lines if line.startswith("  tmux ")]
        self.assertGreater(len(tmux_lines), 0)
        self.assertEqual([line for line in tmux_lines
                          if not line.startswith("  tmux -L run-pi-S1 ")], [])
        self.assertEqual(sum("new-session" in line and pi + " --no-builtin-tools" in line
                             for line in tmux_lines), 1)


class SplitLayoutTest(LauncherCase):
    def cmds(self):
        return [e["argv"][2:] for e in self.log()]

    def test_tabs_layout_records_no_panes(self):
        self.assertEqual(self.launch(), 0)
        cmds = self.cmds()
        self.assertEqual([c for c in cmds if "-P" in c or c[0] == "split-window"], [])
        handoff = [e for e in self.log() if "handoff" in e][0]["handoff"]
        self.assertIsNone(handoff["agent_pane"])
        self.assertEqual(handoff["settings"]["focus"], "auto")

    def test_split_starts_both_panes_in_one_window(self):
        self.settings.update(layout="split", split_ratio=60)
        self.assertEqual(self.launch(), 0)
        cmds = self.cmds()
        self.assertEqual([c for c in cmds if c[0] == "new-window"], [])
        (split,) = [c for c in cmds if c[0] == "split-window"]
        self.assertEqual(split[:5], ["split-window", "-h", "-d", "-l", "40%"])
        handoff = [e for e in self.log() if "handoff" in e][0]
        self.assertEqual(handoff["handoff"]["agent_pane"], "%0")
        self.assertEqual(handoff["handoff"]["settings"]["focus"], "auto")
        self.assertEqual(handoff["handoff_mode"], "0o600")
        self.assertIn(["set-option", "-p", "-t", "%0", "@runpi_name", "agent"], cmds)
        self.assertIn(["set-option", "-p", "-t", "%1", "@runpi_name", "run"], cmds)
        (hold,) = [c for c in cmds if c[:2] == ["bind-key", "p"]]
        self.assertEqual(hold[hold.index("select-pane") + 1:hold.index("select-pane") + 4],
                         ["-Z", "-t", "%1"])
        (goto,) = [c for c in cmds if c[:2] == ["bind-key", "g"]]
        self.assertIn(" goto --tmux %s --panes %%0,%%1 " % self.tmux, goto[-1])
        self.assertFalse(os.path.exists(self.layout().handoff))

    def dry(self):
        out = io.StringIO()
        self.settings.update(extensions=[], layout="auto")
        launcher.launch(self.settings, "S1", None, self.env, dry_run=True,
                        run_bin=self.run_bin, pi_bin=self.pi, tmux_bin="tmux",
                        serve_argv=["serve"], out=out)
        return out.getvalue()

    def test_auto_layout_by_launch_width(self):
        for columns, split in ((159, False), (160, True), (None, False)):
            with self.subTest(columns=columns), mock.patch.object(
                    launcher, "terminal_columns", return_value=columns):
                text = self.dry()
                self.assertEqual(text.count("split-window -h"), int(split))
                self.assertEqual(text.count("new-window -d"), int(not split))
                self.assertEqual("--panes" in text and "<agent-pane>,<run-pane>" in text, split)
        self.assertFalse(os.path.exists(self.state))

    def test_focus_value_applies_to_both_layouts(self):
        cases = (("auto", 160, "auto"), ("auto", 80, "auto"),
                 ("manual", 160, "manual"), ("manual", 80, "manual"))
        for focus, columns, want in cases:
            with self.subTest(focus=focus, columns=columns), mock.patch.object(
                    launcher, "terminal_columns", return_value=columns):
                self.settings["focus"] = focus
                text = self.dry()
                self.assertGreater(text.count("--focus %s" % want), 0)
                self.assertEqual(text.count("--focus %s" % ({"auto", "manual"} - {want}).pop()), 0)

    def test_terminal_columns_without_terminal(self):
        with mock.patch.object(launcher.os, "get_terminal_size", side_effect=OSError):
            self.assertIsNone(launcher.terminal_columns(None))
        with mock.patch.object(launcher.os, "get_terminal_size",
                               return_value=os.terminal_size((200, 50))):
            self.assertEqual(launcher.terminal_columns(None), 200)

    def test_serve_pane_needs_its_own_pane_id_in_split(self):
        path = os.path.join(self.tmp, "serve.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"settings": self.settings, "session": "S1", "token": "t",
                       "agent_pane": "%0"}, handle)
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(launcher.serve_pane(path, {}), 1)
        self.assertIn("cannot read launch state", err.getvalue())


class ServePaneTest(LauncherCase):
    def test_unreadable_handoff(self):
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(launcher.serve_pane(os.path.join(self.tmp, "none"), self.env), 1)
        self.assertIn("launch state", err.getvalue())

    def served_runcli(self, agent_pane, env):
        path = os.path.join(self.tmp, "serve.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"settings": self.settings, "session": "S1", "token": "t",
                       "run": self.run_bin, "tmux": self.tmux,
                       "agent_pane": agent_pane}, handle)
        with mock.patch.object(launcher, "Broker") as broker, \
                mock.patch.object(launcher.signal, "signal") as handlers, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(launcher.serve_pane(path, env), 0)
        self.served = broker.return_value, handlers
        return broker.call_args.args[3]

    def test_sigint_keeps_the_broker_and_sigterm_stops_it(self):
        signal = launcher.signal
        self.served_runcli(None, self.env)
        served, calls = self.served
        handlers = {c.args[0]: c.args[1] for c in calls.call_args_list}
        self.assertEqual(set(handlers), {signal.SIGHUP, signal.SIGTERM, signal.SIGINT})
        # SIG_IGN would be inherited by `run` and the step, so Ctrl+C would not stop it.
        self.assertNotIn(handlers[signal.SIGINT], (signal.SIG_IGN, signal.SIG_DFL))
        handlers[signal.SIGINT](signal.SIGINT, None)
        served.shutdown.assert_not_called()
        for sig in (signal.SIGTERM, signal.SIGHUP):
            handlers[sig](sig, None)
        self.assertEqual(served.shutdown.call_count, 2)

    def test_replay_printed_before_serving(self):
        steps = [{"step": "1", "outcome": "ok", "status": "ok (1s)"}]
        texts = {"S1/1/script": "echo hi\n", "S1/1/out": "hi\n"}
        env = dict(self.env, FAKE_RUN_STEPS=json.dumps(steps),
                   FAKE_RUN_STEP_TEXT=json.dumps(texts))
        path = os.path.join(self.tmp, "serve.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"settings": self.settings, "session": "S1", "token": "t",
                       "run": self.run_bin, "tmux": self.tmux}, handle)
        seen = []
        with mock.patch.object(launcher, "Broker") as broker, \
                mock.patch.object(launcher.signal, "signal"), \
                contextlib.redirect_stderr(io.StringIO()) as err, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            broker.return_value.serve_forever.side_effect = \
                lambda: seen.append(out.getvalue())
            self.assertEqual(launcher.serve_pane(path, env), 0)
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].count("echo hi\n"), 1)
        self.assertEqual(seen[0].count("\nhi\n[S1/1] ok (1s)\n"), 1)

    def test_card_frame_only_in_split_run_pane(self):
        split_env = dict(self.env, TMUX_PANE="%1")
        cases = ((None, self.env, {}, None),
                 ("%0", split_env, {}, "full"),
                 ("%0", split_env, {"card_frame": "open"}, "open"),
                 (None, dict(self.env, RUN_BLOCK_CARD_FRAME="x"), {}, "x"),
                 ("%0", dict(split_env, RUN_BLOCK_CARD_FRAME="x"), {"card_frame": "open"}, "x"))
        for agent, env, kw, want in cases:
            with self.subTest(agent=agent, kw=kw, inherited=env.get("RUN_BLOCK_CARD_FRAME")):
                self.settings.update(defaults(), state_dir=self.state, config_path="x", **kw)
                frame = self.served_runcli(agent, env).env.get("RUN_BLOCK_CARD_FRAME")
                self.assertEqual(frame, want)


class SessionFlowTest(LauncherCase):
    def run_log(self):
        path = self.env["FAKE_RUN_LOG"]
        if not os.path.exists(path):
            return []
        return [json.loads(line) for line in read(path).splitlines()]

    def test_bundle_mode_starts_session_before_launch(self):
        self.env["FAKE_RUN_START_SESSION"] = "N1"
        with contextlib.redirect_stdout(io.StringIO()):
            code = launcher.launch(self.settings, None, None, self.env, run_bin=self.run_bin,
                                   pi_bin=self.pi, tmux_bin=self.tmux, serve_argv=["serve"],
                                   bundle="the bundle")
        self.assertEqual(code, 0)
        rows = self.run_log()
        self.assertEqual(rows[0]["args"][:3], ["--start", "--confirm", "--json-out"])
        self.assertEqual(rows[0]["stdin"], "the bundle")
        self.assertEqual(rows[1]["args"][:2], ["--show", "N1"])
        self.assertTrue(os.path.isdir(os.path.join(self.state, "N1", "ro")))

    def test_start_card_gets_no_card_frame(self):
        self.env["FAKE_RUN_START_SESSION"] = "N1"
        self.settings.update(layout="split")
        for inherited in (None, "x"):
            with self.subTest(inherited=inherited):
                if inherited:
                    self.env["RUN_BLOCK_CARD_FRAME"] = inherited
                if os.path.exists(self.env["FAKE_RUN_LOG"]):
                    os.unlink(self.env["FAKE_RUN_LOG"])
                with contextlib.redirect_stdout(io.StringIO()):
                    launcher.launch(self.settings, None, None, self.env, run_bin=self.run_bin,
                                    pi_bin=self.pi, tmux_bin=self.tmux, serve_argv=["serve"],
                                    bundle="the bundle")
                rows = self.run_log()
                self.assertEqual(rows[0]["args"][0], "--start")
                for row in rows:
                    self.assertEqual(row["env"].get("RUN_BLOCK_CARD_FRAME"), inherited)

    def test_attach_gets_terminal_stdin_for_piped_bundle(self):
        self.env["FAKE_RUN_START_SESSION"] = "N1"
        real = launcher.subprocess.run
        with mock.patch.object(launcher.subprocess, "run", wraps=real) as spy:
            with contextlib.redirect_stdout(io.StringIO()):
                code = launcher.launch(self.settings, None, None, self.env,
                                       run_bin=self.run_bin, pi_bin=self.pi,
                                       tmux_bin=self.tmux, serve_argv=["serve"],
                                       bundle="the bundle")
        self.assertEqual(code, 0)
        self.assertIn("attach-session", spy.call_args.args[0])
        self.assertIs(spy.call_args.kwargs["stdin"], self.tty)

    def test_missing_terminal_fails_before_session_start(self):
        self.open_tty.side_effect = LauncherError("no controlling terminal: x")
        with self.assertRaisesRegex(LauncherError, "no controlling terminal"):
            launcher.launch(self.settings, None, None, self.env, run_bin=self.run_bin,
                            pi_bin=self.pi, tmux_bin=self.tmux, bundle="b")
        self.assertEqual(self.run_log(), [])
        self.assertFalse(os.path.exists(self.state))
        self.assertFalse(os.path.exists(self.tmux_log))

    def test_open_tty_without_terminal_is_one_line_error(self):
        with mock.patch.object(launcher, "tty_path", return_value=None):
            with self.assertRaises(LauncherError) as ctx:
                REAL_OPEN_TTY()
        self.assertNotIn("\n", str(ctx.exception))

    def test_tty_path_resolution_order(self):
        names = {0: "/dev/pts/0", 1: "/dev/pts/1", 2: "/dev/pts/2"}

        def fake(fd):
            if fd in names:
                return names[fd]
            raise OSError("not a tty")

        with mock.patch("os.ttyname", side_effect=fake):
            self.assertEqual(launcher.tty_path(), "/dev/pts/1")
            del names[1]
            self.assertEqual(launcher.tty_path(), "/dev/pts/2")
            del names[2]
            self.assertEqual(launcher.tty_path(), "/dev/pts/0")
            names[1] = "/dev/tty"
            names[0] = "/dev/tty"
            with mock.patch.object(launcher, "_proc_tty_path", return_value="/dev/pts/9"):
                self.assertEqual(launcher.tty_path(), "/dev/pts/9")
            del names[0], names[1]
            with mock.patch.object(launcher, "_proc_tty_path", return_value=None):
                self.assertIsNone(launcher.tty_path())

    def test_proc_tty_number_maps_to_pts(self):
        def stat(number):
            return "1 (a b) S 1 1 1 %d 0 0" % number

        for number, want in ((136 << 8 | 22, "/dev/pts/22"),
                             (136 << 8 | 5 | (3 << 20), "/dev/pts/773"),
                             (4 << 8 | 1, None), (0, None)):
            with self.subTest(number=number):
                with mock.patch("builtins.open", mock.mock_open(read_data=stat(number))):
                    self.assertEqual(launcher._proc_tty_path(), want)
        with mock.patch("builtins.open", side_effect=OSError("x")):
            self.assertIsNone(launcher._proc_tty_path())

    def test_open_tty_opens_resolved_device(self):
        with mock.patch.object(launcher, "tty_path", return_value=os.devnull):
            with REAL_OPEN_TTY() as handle:
                self.assertEqual(handle.name, os.devnull)
        with mock.patch.object(launcher, "tty_path", return_value=self.tmp + "/none"):
            with self.assertRaisesRegex(LauncherError, "cannot open terminal"):
                REAL_OPEN_TTY()

    def test_start_failure_launches_nothing(self):
        self.env["FAKE_RUN_START_FAIL"] = "1"
        with self.assertRaises(RunError):
            launcher.launch(self.settings, None, None, self.env, run_bin=self.run_bin,
                            pi_bin=self.pi, tmux_bin=self.tmux, bundle="b")
        self.assertFalse(os.path.exists(self.state))
        self.assertFalse(os.path.exists(self.tmux_log))

    def test_cancelled_start_launches_nothing(self):
        self.env["FAKE_RUN_START_CANCEL"] = "1"
        with self.assertRaises(RunCancelled):
            launcher.launch(self.settings, None, None, self.env, run_bin=self.run_bin,
                            pi_bin=self.pi, tmux_bin=self.tmux, bundle="b")
        self.assertFalse(os.path.exists(self.state))
        self.assertFalse(os.path.exists(self.tmux_log))
        self.assertEqual([r["args"][0] for r in self.run_log()], ["--start"])

    def test_bound_session_never_confirms(self):
        with contextlib.redirect_stdout(io.StringIO()):
            launcher.launch(self.settings, "S1", None, self.env, run_bin=self.run_bin,
                            pi_bin=self.pi, tmux_bin=self.tmux, serve_argv=["serve"])
        for row in self.run_log():
            self.assertNotIn("--confirm", row["args"])

    def test_rule_only_start_without_bundle(self):
        self.env.update(FAKE_RUN_START_SESSION="R1", FAKE_RUN_TTY="1")
        with contextlib.redirect_stdout(io.StringIO()):
            code = launcher.launch(self.settings, None, None, self.env, run_bin=self.run_bin,
                                   pi_bin=self.pi, tmux_bin=self.tmux, serve_argv=["serve"])
        self.assertEqual(code, 0)
        rows = self.run_log()
        self.assertEqual(rows[0]["args"][:3], ["--start", "--confirm", "--json-out"])
        self.assertNotIn("stdin", rows[0])
        self.assertEqual(rows[1]["args"][:2], ["--show", "R1"])
        self.assertTrue(os.path.isdir(os.path.join(self.state, "R1", "ro")))

    def test_launch_passes_prompts_to_the_start(self):
        self.env["FAKE_RUN_START_SESSION"] = "N1"
        with contextlib.redirect_stdout(io.StringIO()):
            code = launcher.launch(self.settings, None, None, self.env, run_bin=self.run_bin,
                                   pi_bin=self.pi, tmux_bin=self.tmux, serve_argv=["serve"],
                                   bundle="b", prompts=["A", "B"])
        self.assertEqual(code, 0)
        rows = self.run_log()
        self.assertEqual(rows[0]["args"][4:], ["--prompt", "A", "--prompt", "B"])
        self.assertNotIn("--prompt", rows[1]["args"])

    def test_bound_launch_rejects_prompts(self):
        with self.assertRaisesRegex(launcher.LauncherError, "--prompt cannot be combined"):
            launcher.launch(self.settings, "S1", None, self.env, run_bin=self.run_bin,
                            pi_bin=self.pi, tmux_bin=self.tmux, prompts=["A"])
        self.assertEqual(self.run_log(), [])

    def test_start_only_passes_prompts_to_the_start(self):
        self.env["FAKE_RUN_START_SESSION"] = "N1"
        self.assertEqual(self.start_only(prompts=["A", "B"])[0], "N1")
        (row,) = self.run_log()
        self.assertEqual(row["args"][4:], ["--prompt", "A", "--prompt", "B"])

    def start_only(self, bundle="b", prompts=()):
        """Run launcher.start_only with stderr on a real file; return (session, stderr)."""
        with tempfile.TemporaryFile("w+") as err:
            with contextlib.redirect_stderr(err):
                session = launcher.start_only(self.settings, self.env, bundle,
                                              run_bin=self.run_bin, prompts=prompts)
            err.seek(0)
            return session, err.read()

    def test_launch_and_start_only_share_the_start_environment(self):
        self.settings.update(auto_start="clean", auto_reopen="off", layout="split")
        self.env["FAKE_RUN_START_SESSION"] = "N1"
        real = launcher.subprocess.run
        with mock.patch.object(launcher.subprocess, "run", wraps=real) as spy:
            with contextlib.redirect_stdout(io.StringIO()):
                launcher.launch(self.settings, None, None, self.env, run_bin=self.run_bin,
                                pi_bin=self.pi, tmux_bin=self.tmux, serve_argv=["serve"],
                                bundle="b")
            self.assertEqual(self.start_only()[0], "N1")
        starts = [c for c in spy.call_args_list if c.args[0][1:2] == ["--start"]]
        self.assertEqual(len(starts), 2)
        self.assertEqual(starts[0].args[0][:4], starts[1].args[0][:4])
        self.assertEqual(starts[0].kwargs["env"], starts[1].kwargs["env"])
        self.assertEqual(starts[1].kwargs["env"]["RUN_BLOCK_AUTO_CONFIRM_REOPEN"], "off")

    def test_start_only_opens_no_tmux_and_routes_run_stdout(self):
        self.env.update(FAKE_RUN_START_SESSION="N1", FAKE_RUN_START_STDOUT="card text")
        session, err = self.start_only()
        self.assertEqual(session, "N1")
        self.assertEqual(err.count("card text"), 1)
        self.assertTrue(self.tty.closed)
        self.assertFalse(os.path.exists(self.tmux_log))
        self.assertFalse(os.path.exists(self.state))
        (row,) = self.run_log()
        self.assertEqual(row["args"][:3], ["--start", "--confirm", "--json-out"])
        self.assertEqual(row["stdin"], "b")

    def test_start_only_rule_only_without_bundle(self):
        self.env.update(FAKE_RUN_START_SESSION="R1", FAKE_RUN_TTY="1")
        self.assertEqual(self.start_only(None)[0], "R1")
        (row,) = self.run_log()
        self.assertNotIn("stdin", row)

    def test_start_only_failures_keep_returned_session(self):
        for extra, kind, want in (({"FAKE_RUN_START_CANCEL": "1"}, RunCancelled, "C1"),
                                  ({"FAKE_RUN_START_FAIL": "1",
                                    "FAKE_RUN_START_FAIL_SESSION": "F1"}, RunError, "F1")):
            with self.subTest(extra=extra):
                self.env.update(extra)
                with self.assertRaises(kind) as ctx:
                    self.start_only()
                for key in extra:
                    del self.env[key]
                self.assertEqual(ctx.exception.session, want)
                self.assertTrue(self.tty.closed)
        self.assertFalse(os.path.exists(self.tmux_log))

    def test_start_only_needs_a_terminal(self):
        self.open_tty.side_effect = LauncherError("no controlling terminal: x")
        with self.assertRaisesRegex(LauncherError, "no controlling terminal"):
            self.start_only()
        self.assertEqual(self.run_log(), [])

    def test_missing_session(self):
        self.env["FAKE_RUN_MISSING"] = "S1"
        with self.assertRaisesRegex(RunError, "no such session"):
            self.launch()
        self.assertFalse(os.path.exists(self.layout().ro))
        self.assertFalse(os.path.exists(self.tmux_log))

    def test_completed_session_is_packed_on_exit(self):
        self.env["FAKE_TMUX_MARK"] = os.path.join(self.state, "S1", "work", "completed")
        self.assertEqual(self.launch(), 0)
        cleans = [r["args"] for r in self.run_log() if "--clean" in r["args"]]
        self.assertEqual(cleans, [["--clean", "S1"]])
        self.assertFalse(os.path.exists(os.path.join(self.layout().work, "completed")))

    def test_open_session_is_not_packed(self):
        self.assertEqual(self.launch(), 0)
        self.assertFalse([r for r in self.run_log() if "--clean" in r["args"]])

    def test_stale_marker_ignored_on_start(self):
        self.launch()
        with open(os.path.join(self.layout().work, "completed"), "w"):
            pass
        self.launch()
        self.assertFalse([r for r in self.run_log() if "--clean" in r["args"]])

    def test_pack_failure_is_a_warning(self):
        self.env["FAKE_TMUX_MARK"] = os.path.join(self.state, "S1", "work", "completed")
        bad = os.path.join(self.tmp, "gone")
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            layout = self.layout()
            os.makedirs(layout.work)
            with open(os.path.join(layout.work, "completed"), "w"):
                pass
            cli = launcher.RunCli(self.settings, self.env, run_bin=bad)
            launcher._pack_completed(layout, cli)
        self.assertIn("cannot pack session S1", err.getvalue())

    def test_continue_active_completed_archived(self):
        for state in ("active", "completed", "archived"):
            with self.subTest(state=state):
                self.env["FAKE_RUN_SHOW_TEXT"] = "system-" + state
                self.launch()
                lay = self.layout()
                self.assertEqual(read(lay.system), "system-%s\n" % state)
                self.assertEqual(read(lay.user), "system-%s\n" % state)
                with open(os.path.join(lay.history, "h.jsonl"), "w"):
                    pass
        wrapper = read_json(self.env["WRAPPER_LOG"])
        self.assertIn("--continue", wrapper["argv"])
        self.assertEqual(wrapper["argv"][wrapper["argv"].index("--session-dir") + 1],
                         self.layout().history)
        shows = [r["args"] for r in self.run_log() if "--show" in r["args"]]
        self.assertEqual(len(shows), 6)
        self.assertTrue(all(a[1] == "S1" for a in shows))

    def test_second_instance_is_rejected(self):
        with launcher.session_lock(self.layout()):
            with self.assertRaisesRegex(LauncherError, "already running"):
                self.launch()
        self.assertEqual(self.launch(), 0)


class ShellWindowTest(LauncherCase):
    def setUp(self):
        super().setUp()
        self.shell = make_script(os.path.join(self.tmp, "shell"), SHELL)
        self.shell_log = os.path.join(self.tmp, "shell.json")
        self.env.update(SHELL=self.shell, SHELL_LOG=self.shell_log)

    def shell_windows(self):
        return [e["argv"][2:] for e in self.log()
                if e["argv"][2:3] == ["new-window"]
                and ("shell" in e["argv"] or "collapsed" in e["argv"])]

    def test_shell_off_leaves_session_unchanged(self):
        self.settings["shell"] = "off"
        self.assertEqual(self.launch(), 0)
        self.assertEqual(self.shell_windows(), [])
        self.assertFalse(os.path.exists(self.shell_log))
        self.assertEqual([c for c in (e["argv"] for e in self.log()) if "shell" in c], [])

    def test_shell_on_starts_third_tab_in_workdir(self):
        self.settings["shell"] = "on"
        self.assertEqual(self.launch(), 0)
        (window,) = self.shell_windows()
        self.assertEqual(window[:7], ["new-window", "-d", "-t", "run-pi-S1:2", "-n", "shell",
                                      "-c"])
        self.assertEqual(window[7], os.getcwd())
        argv = shlex.split(window[-1])
        self.assertEqual(argv[0], "env")
        self.assertEqual(argv[-2:], [self.shell, "-l"])
        self.assertEqual(argv[1:-2:2], ["-u"] * len(launcher.CONTRACT_KEYS))
        self.assertEqual(argv[2:-2:2], list(launcher.CONTRACT_KEYS))
        cmds = [e["argv"][2:] for e in self.log()]
        self.assertGreater([c[0] for c in cmds].index("select-window"), cmds.index(window))

    def test_default_settings_start_shell_tab(self):
        self.settings["shell"] = defaults()["shell"]
        self.assertEqual(self.launch(), 0)
        self.assertEqual([w[3:6] for w in self.shell_windows()],
                         [["run-pi-S1:2", "-n", "shell"]])

    def test_shell_environment_has_no_token_or_socket(self):
        self.settings["shell"] = "on"
        self.assertEqual(self.launch(), 0)
        env = read_json(self.shell_log)
        lay = self.layout()
        token = read_json(lay.bridge)["token"]
        self.assertEqual([k for k in env if k.startswith("RUN_PI_")], [])
        for secret in (token, lay.socket, lay.rw, lay.ro):
            with self.subTest(secret=secret):
                self.assertEqual([k for k, v in env.items() if secret in v], [])

    def test_split_starts_shell_in_holding_window(self):
        self.settings.update(shell="on", layout="split")
        self.assertEqual(self.launch(), 0)
        (window,) = self.shell_windows()
        self.assertEqual(window[3:6], ["run-pi-S1:1", "-n", "collapsed"])
        entries = self.log()
        (handoff,) = [e["handoff"] for e in entries if "handoff" in e]
        self.assertEqual((handoff["agent_pane"], handoff["shell_pane"]), ("%0", "%2"))
        cmds = [e["argv"][2:] for e in entries]
        self.assertLess(cmds.index(window), [c[0] for c in cmds].index("split-window"))
        self.assertEqual(cmds.count(["set-option", "-p", "-t", "%2", "@runpi_name", "shell"]), 1)
        self.assertTrue([c for c in cmds if any("--panes %0,%1,%2" in a for a in c)])

    def test_missing_login_shell_fails_before_state(self):
        self.settings["shell"] = "on"
        del self.env["SHELL"]
        with mock.patch.object(launcher.pwd, "getpwuid", side_effect=KeyError):
            with self.assertRaisesRegex(LauncherError, "login shell"):
                self.launch()
        self.assertFalse(os.path.exists(self.state))

    def test_account_shell_without_shell_variable(self):
        del self.env["SHELL"]
        entry = mock.Mock(pw_shell="/bin/acct")
        with mock.patch.object(launcher.pwd, "getpwuid", return_value=entry):
            self.assertEqual(launcher.shell_argv(self.env)[-2:], ["/bin/acct", "-l"])


if __name__ == "__main__":
    unittest.main()
