import contextlib
import io
import json
import os
import tempfile
import unittest
import unicodedata
from unittest import mock

from helpers import TmpDirCase, make_fake_run, run_cli
import cli
import launcher
import runcli
from config import ConfigError


def width(line):
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in line)


class Tty(io.StringIO):
    def isatty(self):
        return True


class ParseArgsTest(unittest.TestCase):
    def test_flags_and_command(self):
        ns, cmd = cli.parse_args(["-s", "s1", "-m", "m", "-e", "a", "-e", "b",
                                  "--auto-start", "clean", "--", "wrapper", "-x"])
        self.assertEqual((ns.session, ns.model, ns.extension), ("s1", "m", ["a", "b"]))
        self.assertEqual(cmd, ["wrapper", "-x"])
        self.assertEqual(cli.flag_values(ns)["extensions"], "a\nb")

    def test_no_command(self):
        self.assertIsNone(cli.parse_args(["-s", "s"])[1])

    def test_errors(self):
        for argv in (["--"], ["--bogus"], ["stray"], ["-s"], ["-s", " "]):
            with self.subTest(argv=argv):
                with self.assertRaises(ConfigError):
                    cli.parse_args(argv)


class MainTest(TmpDirCase):
    def env(self, text=""):
        return {"RUN_PI_CONFIG": self.write_config(text)}

    def stub_path(self):
        """Directory with stub `run` and `pi` executables for --dry-run."""
        bindir = os.path.join(self.tmp, "bin")
        os.mkdir(bindir)
        for name in ("run", "pi"):
            path = os.path.join(bindir, name)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("#!/bin/sh\n")
            os.chmod(path, 0o755)
        return bindir

    def test_version_and_help(self):
        code, out, err = run_cli(["-V"])
        self.assertEqual((code, out.strip(), err), (0, "run-pi " + cli.VERSION, ""))
        code, out, err = run_cli(["--help"])
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Usage:", out)
        self.assertIn("Environment:", out)
        self.assertEqual(out.count("RUN_PI_CONFIG"), 1)
        self.assertEqual(out.count("\nExit codes:\n"), 1)

    def test_help_layout(self):
        text = cli.help_text()
        for line in text.splitlines():
            self.assertLessEqual(width(line), 100, line)
        for flag in ("--session", "--model", "--thinking", "--extension", "--auto-start",
                     "--auto-allow", "--auto-end-bytes", "--auto-reopen", "--auto-max-steps",
                     "--dry-run", "--start-only", "--version", "--help"):
            self.assertIn(flag, text)

    def test_argument_error_exit_2(self):
        code, out, err = run_cli(["--nope"], self.env())
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("run-pi: error:"))

    def test_config_error_exit_2(self):
        code, _, err = run_cli([], self.env("[default]\nbad = 1\n"))
        self.assertEqual(code, 2)
        self.assertIn("unknown key 'bad'", err)

    def test_invalid_label_fails_at_launch(self):
        for raw in ("", "a\tb", "x" * 40):
            with self.subTest(raw=raw):
                code, out, err = run_cli(["--label", raw], self.env())
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(err.count("invalid value for 'label'"), 1)

    def test_unusable_help_file_fails_at_launch(self):
        big = os.path.join(self.tmp, "big.md")
        with open(big, "wb") as handle:
            handle.write(b"a" * (cli.HELP_FILE_MAX_BYTES + 1))
        bad = os.path.join(self.tmp, "bad.md")
        with open(bad, "wb") as handle:
            handle.write(b"\xff")
        for path in (os.path.join(self.tmp, "gone.md"), big, bad):
            with self.subTest(path=path):
                code, out, err = run_cli(["--help-file", path], self.env())
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(err.count("run-pi: error: help file %s: " % path), 1)

    def test_dry_run_accepts_a_help_file(self):
        path = os.path.join(self.tmp, "help.md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("# Wrapper\n")
        env = dict(self.env(), RUN_PI_STATE_DIR=os.path.join(self.tmp, "state"),
                   PATH=self.stub_path())
        code, out, err = run_cli(["-s", "s1", "-n", "--help-file", path], env)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.count("--help-file"), 2)

    def test_dry_run_label_shows_in_status_and_keeps_session_name(self):
        env = dict(self.env(), RUN_PI_STATE_DIR=os.path.join(self.tmp, "state"),
                   PATH=self.stub_path())
        code, out, err = run_cli(["-s", "s1", "-n", "--label", "my-agent"], env)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.count("my-agent-s1"), 1)
        self.assertEqual(out.count("run-pi-s1 |"), 0)
        self.assertGreater(out.count("-L run-pi-s1"), 1)

    def test_flag_validation_error(self):
        code, _, err = run_cli(["--auto-start", "x"], self.env())
        self.assertEqual(code, 2)
        self.assertIn("auto_start", err)

    def test_auto_reopen_flag_precedence_and_env_contract(self):
        key = "RUN_BLOCK_AUTO_CONFIRM_REOPEN"
        for cfg, args, want in (("", [], "on"),
                                ("[default]\nauto_reopen = off\n", [], "off"),
                                ("", ["--auto-reopen", "off"], "off"),
                                ("[default]\nauto_reopen = on\n", [], "on"),
                                ("[default]\nauto_reopen = on\n",
                                 ["--auto-reopen", "off"], "off"),
                                ("", ["--auto-reopen", "on"], "on")):
            with self.subTest(cfg=cfg, args=args):
                with mock.patch.object(cli, "launch", return_value=0) as launch:
                    code, _, err = run_cli(["-s", "S1"] + args, self.env(cfg))
                self.assertEqual(code, 0, msg=err)
                env = runcli.build_env({}, launch.call_args[0][0])
                self.assertEqual(env[key], want)

    def test_auto_reopen_invalid_value(self):
        code, _, err = run_cli(["--auto-reopen", "yes"], self.env())
        self.assertEqual(code, 2)
        self.assertIn("auto_reopen", err)

    def test_auto_max_steps_flag_precedence_and_invalid(self):
        for cfg, args, want in (("", [], 0),
                                ("[default]\nauto_max_steps = 5\n", [], 5),
                                ("[default]\nauto_max_steps = 5\n",
                                 ["--auto-max-steps", "2"], 2)):
            with self.subTest(cfg=cfg, args=args):
                with mock.patch.object(cli, "launch", return_value=0) as launch:
                    code, _, err = run_cli(["-s", "S1"] + args, self.env(cfg))
                self.assertEqual(code, 0, msg=err)
                self.assertEqual(launch.call_args[0][0]["auto_max_steps"], want)
        for args in (["--auto-max-steps", "x"], ["--auto-max-steps", "-1"]):
            with self.subTest(args=args):
                code, _, err = run_cli(args, self.env())
                self.assertEqual(code, 2)
                self.assertIn("auto_max_steps", err)

    def test_missing_explicit_config(self):
        code, _, err = run_cli([], {"RUN_PI_CONFIG": os.path.join(self.tmp, "no")})
        self.assertEqual(code, 2)
        self.assertIn("cannot read", err)

    def test_prompts_reach_launch_in_order(self):
        for argv, prompts in ((["-p", "A", "--prompt", "B c"], ["A", "B c"]), ([], [])):
            with self.subTest(argv=argv):
                with mock.patch.object(cli, "launch", return_value=0) as launch:
                    code, _, err = run_cli(argv, self.env(), io.StringIO("bundle"))
                self.assertEqual(code, 0, msg=err)
                self.assertEqual(launch.call_args.kwargs["prompts"], prompts)

    def test_prompt_usage_errors_exit_2(self):
        for argv, msg in ((["-s", "S1", "-p", "A"], "--prompt cannot be combined with "
                           "-s/--session"),
                          (["-p", ""], "--prompt must not be empty"),
                          (["-p", "A", "-p", " \n"], "--prompt must not be empty"),
                          (["config", "-p", "A"], "config takes only setting flags"),
                          (["--update", "-p", "A"], "take no other options")):
            with self.subTest(argv=argv):
                with mock.patch.object(cli, "launch") as launch, \
                        mock.patch.object(cli, "self_main") as self_main:
                    code, out, err = run_cli(argv, self.env(), io.StringIO("bundle"))
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(err.count(msg), 1)
                self.assertFalse(launch.called or self_main.called)

    def test_terminal_stdin_starts_rule_only_session(self):
        with mock.patch.object(cli, "launch", return_value=0) as launch:
            code, out, err = run_cli([], self.env("[default]\nmodel = m\n"), Tty())
        self.assertEqual((code, out, err), (0, "", ""))
        self.assertIsNone(launch.call_args.args[1])
        self.assertIsNone(launch.call_args.kwargs["bundle"])

    def test_piped_bundle_starts_session(self):
        with mock.patch.object(cli, "launch", return_value=0) as launch:
            code, _, err = run_cli([], self.env(), io.StringIO("the bundle"))
        self.assertEqual(code, 0, msg=err)
        self.assertEqual(launch.call_args.kwargs["bundle"], "the bundle")

    def test_empty_piped_bundle_fails(self):
        code, out, err = run_cli([], self.env(), io.StringIO(" \n"))
        self.assertEqual((code, out), (1, ""))
        self.assertIn("empty bundle", err)

    def test_dry_run_needs_session_for_bundle(self):
        code, _, err = run_cli(["-n"], self.env(), io.StringIO("bundle"))
        self.assertEqual(code, 1)
        self.assertIn("--dry-run needs -s", err)

    def test_dry_run_reaches_launcher(self):
        state = os.path.join(self.tmp, "state")
        bindir = self.stub_path()
        env = dict(self.env("[default]\nmodel = m\n"), RUN_PI_STATE_DIR=state, PATH=bindir)
        code, out, err = run_cli(["-s", "s1", "-n"], env)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("RUN_PI_MODEL=m", out)
        self.assertEqual(out.splitlines().count("run: " + os.path.join(bindir, "run")), 1)
        self.assertFalse(os.path.exists(state))

    def test_cancelled_start_exit_130(self):
        for stdin in (io.StringIO("bundle"), Tty()):
            with self.subTest(tty=stdin.isatty()):
                with mock.patch.object(cli, "launch",
                                       side_effect=runcli.RunCancelled("x")):
                    code, out, err = run_cli([], self.env(), stdin)
                self.assertEqual((code, out), (130, ""))
                self.assertEqual(err, "run-pi: session start cancelled\n")

    def test_launcher_error_exit_1(self):
        env = dict(self.env(), PATH=self.stub_path())
        code, _, err = run_cli(["-s", "bad/name", "-n"], env)
        self.assertEqual(code, 1)
        self.assertIn("invalid session name", err)

    def test_serve_pane_arguments(self):
        self.assertEqual(run_cli(["--serve-pane"])[0], 2)
        code, _, err = run_cli(["--serve-pane", os.path.join(self.tmp, "none")])
        self.assertEqual(code, 1)
        self.assertIn("launch state", err)


class StartOnlyTest(TmpDirCase):
    OK = '{"schema": 1, "ok": true, "session": "N1"}\n'

    def env(self, text=""):
        return {"RUN_PI_CONFIG": self.write_config(text)}

    def start(self, argv, stdin=None, **kw):
        """run_cli with cli.start_only and cli.launch mocked; return (code, out, err, start)."""
        with mock.patch.object(cli, "start_only", **kw) as start, \
                mock.patch.object(cli, "launch") as launch:
            code, out, err = run_cli(["--start-only"] + argv, self.env(), stdin or Tty())
        self.assertFalse(launch.called)
        return code, out, err, start

    def test_incompatible_options_exit_2(self):
        for args, flag in ((["-s", "S1"], "-s/--session"), (["-n"], "-n/--dry-run"),
                           (["--", "wrapper"], "-- CMD..."), (["--update"], "--update"),
                           (["--uninstall"], "--uninstall")):
            with self.subTest(args=args):
                with mock.patch.object(cli, "self_main") as self_main:
                    code, out, err, start = self.start(args, return_value="N1")
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(err, "run-pi: error: --start-only cannot be combined "
                                      "with %s\n" % flag)
                self.assertFalse(start.called or self_main.called)

    def test_prompts_reach_the_start(self):
        code, out, err, start = self.start(["-p", "A", "-p", "B"], return_value="N1")
        self.assertEqual((code, out), (0, self.OK), msg=err)
        self.assertEqual(start.call_args.kwargs["prompts"], ["A", "B"])

    def test_config_command_rejects_start_only(self):
        code, out, err = run_cli(["config", "--start-only"], self.env())
        self.assertEqual((code, out), (2, ""))
        self.assertIn("only setting flags", err)

    def test_setting_flags_and_config_reach_the_start(self):
        with mock.patch.object(cli, "start_only", return_value="N1") as start:
            code, out, err = run_cli(["--start-only", "--auto-start", "clean"],
                                     self.env("[default]\nauto_reopen = off\n"), Tty())
        self.assertEqual((code, out, err), (0, self.OK, ""))
        settings = start.call_args.args[0]
        self.assertEqual(settings["auto_start"], "clean")
        env = runcli.build_env({}, settings)
        self.assertEqual(env["RUN_BLOCK_AUTO_CONFIRM_REOPEN"], "off")
        code, out, err, start = self.start(["--auto-start", "x"], return_value="N1")
        self.assertEqual((code, out), (2, ""))
        self.assertFalse(start.called)

    def test_success_prints_one_json_line(self):
        code, out, err, start = self.start([], return_value="N1")
        self.assertEqual((code, out, err), (0, self.OK, ""))
        self.assertIsNone(start.call_args.args[2])

    def test_piped_bundle_reaches_the_start(self):
        code, out, _, start = self.start([], io.StringIO("the bundle"), return_value="N1")
        self.assertEqual((code, out), (0, self.OK))
        self.assertEqual(start.call_args.args[2], "the bundle")

    def test_cancel_and_failure_print_error_lines(self):
        for exc, want, kind in ((runcli.RunCancelled("session start cancelled", session="C1"),
                                 130, "cancelled"),
                                (runcli.RunCancelled("session start cancelled"), 130,
                                 "cancelled"),
                                (runcli.RunError("run: start refused", session="F1"), 1,
                                 "failed"),
                                (launcher.LauncherError("no controlling terminal"), 1,
                                 "failed")):
            with self.subTest(exc=exc, session=getattr(exc, "session", None)):
                code, out, err, _ = self.start([], side_effect=exc)
                self.assertEqual(code, want)
                self.assertEqual(out.count("\n"), 1)
                doc = json.loads(out)
                expected = {"schema": 1, "ok": False,
                            "error": {"code": kind, "message": str(exc)}}
                if getattr(exc, "session", None):
                    expected["session"] = exc.session
                self.assertEqual(doc, expected)
                self.assertTrue(err.startswith("run-pi: "))

    def test_empty_piped_bundle_fails_as_in_launch(self):
        code, out, err, start = self.start([], io.StringIO(" \n"), return_value="N1")
        self.assertEqual(code, 1)
        self.assertEqual(err, "run-pi: error: empty bundle on stdin\n")
        self.assertEqual(json.loads(out), {"schema": 1, "ok": False, "error": {
            "code": "failed", "message": "empty bundle on stdin"}})
        self.assertFalse(start.called)

    def test_run_stdout_goes_to_stderr(self):
        bindir = os.path.join(self.tmp, "bin")
        os.mkdir(bindir)
        run = make_fake_run(bindir)
        env = dict(self.env(), PATH=bindir, FAKE_RUN_LOG=os.path.join(self.tmp, "log"),
                   FAKE_RUN_START_SESSION="N1", FAKE_RUN_START_STDOUT="card text")
        out = io.StringIO()
        real = launcher.subprocess.run
        with tempfile.TemporaryFile("w+") as err, \
                mock.patch.object(launcher, "open_tty",
                                  side_effect=lambda: open(os.devnull, "rb")), \
                mock.patch.object(launcher.subprocess, "run", wraps=real) as spy:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["--start-only"], env, io.StringIO("b"))
            err.seek(0)
            text = err.read()
        self.assertEqual((code, out.getvalue()), (0, self.OK), msg=text)
        self.assertEqual(text.count("card text"), 1)
        self.assertEqual([c.args[0][0] for c in spy.call_args_list], [run])


class LayoutFlagTest(unittest.TestCase):
    def test_layout_flag_maps_to_config_key(self):
        import cli
        ns, _ = cli.parse_args(["--layout", "split"])
        self.assertEqual(cli.flag_values(ns)["layout"], "split")
        self.assertIsNone(cli.flag_values(cli.parse_args([])[0])["layout"])

    def test_label_flag_maps_to_config_key(self):
        ns, _ = cli.parse_args(["--label", "my-agent"])
        self.assertEqual(cli.flag_values(ns)["label"], "my-agent")
        self.assertIsNone(cli.flag_values(cli.parse_args([])[0])["label"])

    def test_shell_flag_maps_to_config_key(self):
        import cli
        ns, _ = cli.parse_args(["--shell", "on"])
        self.assertEqual(cli.flag_values(ns)["shell"], "on")
        self.assertIsNone(cli.flag_values(cli.parse_args([])[0])["shell"])


class ConfigCommandTest(TmpDirCase):
    def test_prints_flag_config_and_default_sources(self):
        env = {"RUN_PI_CONFIG": self.write_config("[default]\nthinking = low\n"),
               "RUN_PI_TOKEN": "s3cret-token"}
        code, out, err = run_cli(["config", "-m", "m", "--auto-start", "clean"], env)
        self.assertEqual((code, err), (0, ""))
        rows = {r[0]: r[1:] for r in (line.split(None, 2) for line in out.splitlines()[3:])}
        self.assertEqual(rows["model"], ["flag", "m"])
        self.assertEqual(rows["auto_start"], ["flag", "clean"])
        self.assertEqual(rows["thinking"], ["config", "low"])
        self.assertEqual(rows["layout"], ["default", "auto"])
        self.assertEqual(out.count("s3cret"), 0)
        self.assertEqual(out.count(env["RUN_PI_CONFIG"]), 1)

    def test_label_source_and_literal_value(self):
        env = {"RUN_PI_CONFIG": self.write_config("[default]\nlabel = my #agent\n")}
        for argv, row in (([], ["config", "my #agent"]),
                          (["--label", "caf\u00e9"], ["flag", "caf\u00e9"])):
            with self.subTest(argv=argv):
                code, out, _ = run_cli(["config"] + argv, env)
                rows = {r[0]: r[1:]
                        for r in (line.split(None, 2) for line in out.splitlines()[3:])}
                self.assertEqual((code, rows["label"]), (0, row))
        code, out, _ = run_cli(["config"], {"RUN_PI_CONFIG": self.write_config("")})
        self.assertEqual(out.count("label   "), 1)

    def test_rejects_non_setting_options(self):
        env = {"RUN_PI_CONFIG": self.write_config("")}
        for argv in (["-s", "S1"], ["-n"], ["--", "x"], ["-V"], ["--bogus"]):
            with self.subTest(argv=argv):
                code, out, err = run_cli(["config"] + argv, env)
                self.assertEqual((code, out), (2, ""))
                self.assertTrue(err.startswith("run-pi: error:"))

    def test_config_errors_and_help(self):
        code, _, err = run_cli(["config"], {"RUN_PI_CONFIG": self.write_config("[x]\n")})
        self.assertEqual(code, 2)
        self.assertIn("unknown section", err)
        code, out, _ = run_cli(["config", "-h"])
        self.assertEqual(code, 0)
        self.assertEqual(out, cli.help_text())


if __name__ == "__main__":
    unittest.main()
