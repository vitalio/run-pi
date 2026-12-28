import io
import os
import unittest
import unicodedata
from unittest import mock

from helpers import TmpDirCase, run_cli
import cli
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

    def test_help_layout(self):
        text = cli.help_text()
        for line in text.splitlines():
            self.assertLessEqual(width(line), 100, line)
        for flag in ("--session", "--model", "--thinking", "--extension", "--auto-start",
                     "--auto-allow", "--auto-end-bytes", "--auto-reopen", "--auto-max-steps", "--dry-run",
                     "--version", "--help"):
            self.assertIn(flag, text)

    def test_argument_error_exit_2(self):
        code, out, err = run_cli(["--nope"], self.env())
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("run-pi: error:"))

    def test_config_error_exit_2(self):
        code, _, err = run_cli([], self.env("[default]\nbad = 1\n"))
        self.assertEqual(code, 2)
        self.assertIn("unknown key 'bad'", err)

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


class LayoutFlagTest(unittest.TestCase):
    def test_layout_flag_maps_to_config_key(self):
        import cli
        ns, _ = cli.parse_args(["--layout", "split"])
        self.assertEqual(cli.flag_values(ns)["layout"], "split")
        self.assertIsNone(cli.flag_values(cli.parse_args([])[0])["layout"])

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
