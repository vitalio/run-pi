import json
import os
import threading
import unittest
from unittest import mock

import helpers
import config
import runcli


class RunCliTest(helpers.TmpDirCase):
    def settings(self, **kw):
        s = config.defaults()
        s.update(kw)
        return s

    def test_wait_clock_round_trip_and_bad_content(self):
        hold = os.path.join(self.tmp, "hold")
        os.makedirs(hold)
        self.assertIsNone(runcli.read_wait(hold))
        runcli.write_wait(hold, 1234.5)
        self.assertEqual(runcli.read_wait(hold), 1234.5)
        self.assertEqual(os.listdir(hold), [runcli.WAIT_NAME])
        with open(runcli.wait_path(hold), "w") as handle:
            handle.write("soon")
        self.assertIsNone(runcli.read_wait(hold))
        for _ in range(2):
            runcli.clear_wait(hold)
        self.assertEqual(os.listdir(hold), [])

    def test_clear_options_removes_only_overrides(self):
        hold = os.path.join(self.tmp, "hold")
        os.makedirs(hold)
        runcli.write_option(hold, "focus", "manual")
        runcli.write_option(hold, "auto_start", "clean")
        runcli.write_option(hold, "lock", "run")
        self.assertEqual(runcli.read_lock(hold), "run")
        for name in ("hold", "sticky", "opt-focus.tmp"):
            with open(os.path.join(hold, name), "w"):
                pass
        runcli.clear_options(hold)
        self.assertEqual(sorted(os.listdir(hold)), ["hold", "sticky"])
        self.assertIsNone(runcli.read_lock(hold))
        runcli.clear_lock(hold)
        settings = self.settings()
        self.assertEqual(runcli.effective_settings(settings, hold), settings)

    def test_clear_options_without_dir_or_overrides(self):
        hold = os.path.join(self.tmp, "hold")
        runcli.clear_options(hold)
        self.assertFalse(os.path.exists(hold))
        os.makedirs(hold)
        runcli.clear_options(hold)
        self.assertEqual(os.listdir(hold), [])

    def test_env_contract_and_stripping(self):
        base = {"PATH": "/bin", "RUN_BLOCK_HEADLESS": "1", "RUN_BLOCK_LABEL": "x",
                "RUN_BLOCK_PARENT_ID": "1", "RUN_BLOCK_AUTO_CONFIRM_START": "clean",
                "RUN_BLOCK_PHASE_FD": "9",
                "RUN_BLOCK_AUTO_CONFIRM_HOLD_FILE": "/evil"}
        env = runcli.build_env(base, self.settings(auto_allow=["git-history", "x"],
                                                    auto_end_bytes=7), "/h/hold")
        self.assertEqual(env["PATH"], "/bin")
        for gone in ("RUN_BLOCK_HEADLESS", "RUN_BLOCK_LABEL", "RUN_BLOCK_PARENT_ID",
                     "RUN_BLOCK_PHASE_FD"):
            self.assertNotIn(gone, env)
        self.assertEqual(env["RUN_BLOCK_AUTO_CONFIRM_START"], "off")
        self.assertEqual(env["RUN_BLOCK_AUTO_CONFIRM_ALLOW"], "git-history,x")
        self.assertEqual(env["RUN_BLOCK_AUTO_CONFIRM_END_BYTES"], "7")
        self.assertEqual(env["RUN_BLOCK_LARGE_OUTPUT_BYTES"], "100000")
        self.assertEqual(env["RUN_BLOCK_HANDOFF"], "tool")
        self.assertEqual(env["RUN_BLOCK_AUTO_CONFIRM_HOLD_FILE"], "/h/hold")
        self.assertNotIn("RUN_BLOCK_AUTO_CONFIRM_HOLD_FILE", runcli.build_env(base, self.settings()))

    def test_reopen_exported_as_run_contract_value(self):
        for value, want in (("off", "off"), ("on", "on")):
            with self.subTest(auto_reopen=value):
                env = runcli.build_env({}, self.settings(auto_reopen=value))
                self.assertEqual(env["RUN_BLOCK_AUTO_CONFIRM_REOPEN"], want)

    def test_card_frame_exported_only_when_enabled(self):
        for kw in ({}, {"card_frame": "open"}):
            with self.subTest(kw=kw):
                env = runcli.build_env({}, self.settings(**kw))
                self.assertNotIn("RUN_BLOCK_CARD_FRAME", env)
        inherited = runcli.build_env({"RUN_BLOCK_CARD_FRAME": "custom"}, self.settings())
        self.assertEqual(inherited["RUN_BLOCK_CARD_FRAME"], "custom")

    def test_card_frame_setting_and_env_precedence(self):
        cases = (({}, {}, "full"), ({}, {"card_frame": "open"}, "open"),
                 ({"RUN_BLOCK_CARD_FRAME": "open"}, {}, "open"),
                 ({"RUN_BLOCK_CARD_FRAME": "custom"}, {"card_frame": "full"}, "custom"))
        for base, kw, want in cases:
            with self.subTest(base=base, kw=kw):
                env = runcli.build_env(base, self.settings(**kw), card_frame=True)
                self.assertEqual(env["RUN_BLOCK_CARD_FRAME"], want)

    def test_calls_reach_run_with_env(self):
        run = helpers.make_fake_run(self.tmp)
        log = os.path.join(self.tmp, "log")
        cli = runcli.RunCli(self.settings(auto_reopen="on"),
                            {"FAKE_RUN_LOG": log}, run_bin=run)
        cli.propose("S", "echo", "S/2", None)
        cli.reject("S/3", "why")
        cli.done("S", "n")
        self.assertEqual(cli.show("S", "system").strip(), "text")
        cli.clean("S")
        with open(log) as handle:
            rows = [json.loads(line) for line in handle]
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[0]["stdin"], "echo")
        self.assertIn("--no-archive", rows[2]["args"])
        self.assertEqual(rows[0]["env"]["RUN_BLOCK_AUTO_CONFIRM_REOPEN"], "on")
        for row in rows:
            self.assertNotIn("RUN_BLOCK_CARD_FRAME", row["env"])

    def test_framed_calls_reach_run_with_card_frame(self):
        run = helpers.make_fake_run(self.tmp)
        log = os.path.join(self.tmp, "log")
        cli = runcli.RunCli(self.settings(), {"FAKE_RUN_LOG": log}, run_bin=run,
                            card_frame=True)
        cli.propose("S", "echo", None, None)
        cli.done("S", "n")
        with open(log) as handle:
            rows = [json.loads(line) for line in handle]
        self.assertEqual([r["env"]["RUN_BLOCK_CARD_FRAME"] for r in rows], ["full", "full"])

    def test_show_argv_per_scope(self):
        run = helpers.make_fake_run(self.tmp)
        log = os.path.join(self.tmp, "log")
        cli = runcli.RunCli(self.settings(), {"FAKE_RUN_LOG": log}, run_bin=run)
        cli.show("S", "system")
        cli.show("S", "user")
        with open(log) as handle:
            rows = [json.loads(line) for line in handle]
        self.assertEqual(rows[0]["args"],
                         ["--show", "S", "--system", "--transport", "api_tool"])
        self.assertEqual(rows[1]["args"], ["--show", "S", "--user"])

    def test_step_list_and_step_parts(self):
        run = helpers.make_fake_run(self.tmp)
        log = os.path.join(self.tmp, "log")
        steps = [{"step": "1", "outcome": "ok"}]
        texts = {"S/1/script": "echo\n", "S/1/out": "hi\n"}
        base = {"FAKE_RUN_LOG": log, "FAKE_RUN_STEPS": json.dumps(steps),
                "FAKE_RUN_STEP_TEXT": json.dumps(texts)}
        cli = runcli.RunCli(self.settings(), base, run_bin=run)
        self.assertEqual(cli.steps("S"), steps)
        self.assertEqual(cli.show("S/1", "script"), "echo\n")
        self.assertEqual(cli.show("S/1", "out"), "hi\n")
        with self.assertRaisesRegex(runcli.RunError, "block S/2 not found"):
            cli.show("S/2", "out")
        with open(log) as handle:
            rows = [json.loads(line) for line in handle]
        self.assertEqual([r["args"] for r in rows],
                         [["--show", "S", "--json"], ["--show", "S/1", "--script"],
                          ["--show", "S/1", "--out"], ["--show", "S/2", "--out"]])

    def test_step_list_must_be_a_list(self):
        run = helpers.make_fake_run(self.tmp)
        base = {"FAKE_RUN_LOG": os.path.join(self.tmp, "log"), "FAKE_RUN_STEPS": '"x"'}
        cli = runcli.RunCli(self.settings(), base, run_bin=run)
        with self.assertRaisesRegex(runcli.RunError, "no step list"):
            cli.steps("S")

    def test_start_returns_session_and_feeds_bundle(self):
        run = helpers.make_fake_run(self.tmp)
        log = os.path.join(self.tmp, "log")
        base = {"FAKE_RUN_LOG": log, "FAKE_RUN_START_SESSION": "N7"}
        cli = runcli.RunCli(self.settings(), base, run_bin=run)
        self.assertEqual(cli.start("bundle text"), "N7")
        with open(log) as handle:
            row = json.loads(handle.readline())
        self.assertEqual(row["stdin"], "bundle text")
        self.assertEqual(row["args"][:3], ["--start", "--confirm", "--json-out"])

    def test_start_without_bundle_inherits_terminal_stdin(self):
        run = helpers.make_fake_run(self.tmp)
        log = os.path.join(self.tmp, "log")
        base = {"FAKE_RUN_LOG": log, "FAKE_RUN_START_SESSION": "R1", "FAKE_RUN_TTY": "1"}
        cli = runcli.RunCli(self.settings(), base, run_bin=run)
        real = runcli.subprocess.run
        with mock.patch.object(runcli.subprocess, "run", wraps=real) as spy:
            self.assertEqual(cli.start(None), "R1")
        self.assertIsNone(spy.call_args.kwargs["input"])
        self.assertNotIn("stdin", spy.call_args.kwargs)
        with open(log) as handle:
            (row,) = [json.loads(line) for line in handle]
        self.assertEqual(row["args"][:3], ["--start", "--confirm", "--json-out"])

    def test_start_passes_prompts_in_order(self):
        run = helpers.make_fake_run(self.tmp)
        log = os.path.join(self.tmp, "log")
        base = {"FAKE_RUN_LOG": log, "FAKE_RUN_START_SESSION": "N1"}
        cli = runcli.RunCli(self.settings(), base, run_bin=run)
        self.assertEqual(cli.start("b", prompts=["A", "B c"]), "N1")
        self.assertEqual(cli.start("b"), "N1")
        with open(log) as handle:
            with_prompts, plain = [json.loads(line)["args"] for line in handle]
        self.assertEqual(with_prompts[:3], ["--start", "--confirm", "--json-out"])
        self.assertEqual(with_prompts[4:], ["--prompt", "A", "--prompt", "B c"])
        self.assertEqual(plain[:3], ["--start", "--confirm", "--json-out"])
        self.assertEqual(len(plain), 4)

    def test_start_failures(self):
        run = helpers.make_fake_run(self.tmp)
        log = os.path.join(self.tmp, "log")
        for extra, text in (({"FAKE_RUN_START_FAIL": "1"}, "start refused"),
                            ({"FAKE_RUN_START_ABORT": "1"}, "not started")):
            with self.subTest(extra=extra):
                cli = runcli.RunCli(self.settings(), dict(extra, FAKE_RUN_LOG=log),
                                    run_bin=run)
                with self.assertRaisesRegex(runcli.RunError, text):
                    cli.start("b")

    def test_start_cancelled_is_distinct(self):
        run = helpers.make_fake_run(self.tmp)
        base = {"FAKE_RUN_START_CANCEL": "1", "FAKE_RUN_LOG": os.path.join(self.tmp, "log")}
        cli = runcli.RunCli(self.settings(), base, run_bin=run)
        with self.assertRaises(runcli.RunCancelled):
            cli.start("b")
        self.assertTrue(issubclass(runcli.RunCancelled, runcli.RunError))

    def test_start_failure_carries_returned_session(self):
        run = helpers.make_fake_run(self.tmp)
        log = os.path.join(self.tmp, "log")
        for extra, kind, want in (({"FAKE_RUN_START_CANCEL": "1"}, runcli.RunCancelled, "C1"),
                                  ({"FAKE_RUN_START_FAIL": "1",
                                    "FAKE_RUN_START_FAIL_SESSION": "F1"}, runcli.RunError, "F1"),
                                  ({"FAKE_RUN_START_FAIL": "1"}, runcli.RunError, None),
                                  ({"FAKE_RUN_START_ABORT": "1"}, runcli.RunError, None)):
            with self.subTest(extra=extra):
                cli = runcli.RunCli(self.settings(), dict(extra, FAKE_RUN_LOG=log),
                                    run_bin=run)
                with self.assertRaises(kind) as ctx:
                    cli.start("b")
                self.assertEqual(ctx.exception.session, want)

    def test_start_passes_stdout_to_run(self):
        run = helpers.make_fake_run(self.tmp)
        base = {"FAKE_RUN_LOG": os.path.join(self.tmp, "log"), "FAKE_RUN_START_SESSION": "N1",
                "FAKE_RUN_START_STDOUT": "card text"}
        cli = runcli.RunCli(self.settings(), base, run_bin=run)
        with open(os.path.join(self.tmp, "out"), "w+", encoding="utf-8") as sink:
            self.assertEqual(cli.start("b", stdout=sink), "N1")
            sink.seek(0)
            self.assertEqual(sink.read(), "card text\n")

    def test_non_start_calls_never_confirm(self):
        run = helpers.make_fake_run(self.tmp)
        log = os.path.join(self.tmp, "log")
        cli = runcli.RunCli(self.settings(), {"FAKE_RUN_LOG": log}, run_bin=run)
        cli.show("S", "user")
        cli.done("S", "n")
        with open(log) as handle:
            rows = [json.loads(line) for line in handle]
        for row in rows:
            self.assertNotIn("--confirm", row["args"])

    @helpers.requires_proc
    def test_step_pid_round_trip(self):
        hold = os.path.join(self.tmp, "hold")
        os.makedirs(hold)
        start = runcli.process_start_time(os.getpid())
        self.assertIsInstance(start, int)
        self.assertTrue(runcli.write_step_pid(hold, os.getpid()))
        self.assertEqual(runcli.read_step_pid(hold), (os.getpid(), start))
        self.assertEqual(os.listdir(hold), ["step-pid"])
        runcli.clear_step_pid(hold)
        runcli.clear_step_pid(hold)
        self.assertIsNone(runcli.read_step_pid(hold))
        for text in ("x 1", "1", "0 5", ""):
            with self.subTest(text=text):
                with open(runcli.step_pid_path(hold), "w") as handle:
                    handle.write(text)
                self.assertIsNone(runcli.read_step_pid(hold))

    def test_step_pid_not_written_for_a_gone_process(self):
        hold = self.tmp
        self.assertIsNone(runcli.process_start_time(2 ** 31 - 1))
        self.assertFalse(runcli.write_step_pid(hold, 2 ** 31 - 1))
        self.assertFalse(os.path.exists(runcli.step_pid_path(hold)))

    def test_start_time_is_read_after_the_command_name(self):
        fields = ["S"] + [str(n) for n in range(4, 22)] + ["4242", "0"]
        stat = "77 (a) b (c)) " + " ".join(fields) + "\n"
        with mock.patch("builtins.open", mock.mock_open(read_data=stat)):
            self.assertEqual(runcli.process_start_time(77), 4242)
        with mock.patch("builtins.open", mock.mock_open(read_data="77 (x) S 1\n")):
            self.assertIsNone(runcli.process_start_time(77))

    def test_execute_reports_the_child_pid_before_waiting(self):
        run = helpers.make_fake_run(self.tmp)
        log = os.path.join(self.tmp, "log")
        out = os.path.join(self.tmp, "out.json")
        cli = runcli.RunCli(self.settings(), {"FAKE_RUN_LOG": log}, run_bin=run)
        seen = []
        self.assertEqual(cli.execute("S/3", "abc", out, on_start=seen.append), 0)
        with open(log) as handle:
            (row,) = [json.loads(line) for line in handle]
        self.assertEqual(seen, [row["pid"]])
        cli = runcli.RunCli(self.settings(), {}, run_bin=os.path.join(self.tmp, "none"))
        with self.assertRaises(runcli.RunError):
            cli.execute("S/3", "abc", out, on_start=seen.append)
        self.assertEqual(len(seen), 1)

    def phase_cli(self, phases):
        self.log = os.path.join(self.tmp, "log")
        base = {"FAKE_RUN_LOG": self.log, "FAKE_RUN_PHASES": json.dumps(phases)}
        return runcli.RunCli(self.settings(), base, run_bin=helpers.make_fake_run(self.tmp))

    def logged(self):
        with open(self.log) as handle:
            return [json.loads(line) for line in handle]

    def test_step_runs_report_phase_events(self):
        phases = [{"phase": "waiting", "card": "start"}, {"phase": "running"},
                  {"phase": "waiting", "card": "end"}, {"phase": "done"}]
        cli = self.phase_cli(phases)
        out = os.path.join(self.tmp, "out.json")
        for fix in (False, True):
            with self.subTest(fix=fix):
                seen = []
                code = cli.execute("S/3", "abc", out, fix=fix,
                                   on_phase=lambda p, c: seen.append((p, c)))
                self.assertEqual(code, 0)
                self.assertEqual(seen, [("waiting", "start"), ("running", None),
                                        ("waiting", "end"), ("done", None)])
        cli.propose("S", "echo", None, None)
        rows = self.logged()
        self.assertEqual(rows[1]["args"][0], "--fix")
        for row in rows[:2]:
            self.assertIn(runcli.PHASE_ENV, row["env"])
        self.assertNotIn(runcli.PHASE_ENV, rows[2]["env"])

    def test_reopen_reports_events_of_the_session(self):
        cli = self.phase_cli([{"phase": "waiting", "card": "start", "ref": "S/1"},
                              {"phase": "waiting", "card": "reopen"}, {"phase": "done"}])
        seen = []
        cli.reopen("S", on_phase=lambda p, c: seen.append((p, c)))
        self.assertEqual(seen, [("waiting", "reopen"), ("done", None)])
        (row,) = self.logged()
        self.assertEqual(row["args"][:2], ["--reopen", "S"])
        self.assertIn(runcli.PHASE_ENV, row["env"])

    def test_foreign_unknown_and_invalid_events_are_ignored(self):
        pad = "y" * runcli.MAX_PHASE_LINE
        cases = (([{"phase": "waiting", "card": "start", "ref": "X/1"}, {"phase": "paused"},
                   {"phase": "running", "schema": 2}, {"phase": "running", "event": "other"},
                   {"phase": "waiting", "card": "end"}, "not json", {"phase": "running"},
                   "x" * 100000, {"phase": "done"}], [("waiting", "end")]),
                 ([{"phase": "running", "pad": pad}, {"phase": "done"}], []))
        out = os.path.join(self.tmp, "out.json")
        for phases, want in cases:
            with self.subTest(want=want):
                cli = self.phase_cli(phases)
                seen = []
                self.assertEqual(cli.execute("S/3", "abc", out,
                                             on_phase=lambda p, c: seen.append((p, c))), 0)
                self.assertEqual(seen, want)
                self.assertEqual(cli.execute("S/3", "abc", out), 0)

    def test_parse_phase_checks_every_field(self):
        base = {"schema": 1, "event": "phase", "ref": "S/3"}
        cases = ((dict(base, phase="waiting", card="end"), ("waiting", "end")),
                 (dict(base, phase="waiting"), ("waiting", None)),
                 (dict(base, phase="waiting", card=5), ("waiting", None)),
                 (dict(base, phase="running", card="end"), ("running", None)),
                 (dict(base, phase="done"), ("done", None)),
                 (dict(base, phase="running", ref="S/4"), None),
                 (dict(base, phase="running", schema=True), None),
                 (dict(base, phase="running", event="state"), None),
                 (dict(base, phase="stopped"), None))
        for doc, want in cases:
            with self.subTest(doc=doc):
                self.assertEqual(runcli.parse_phase(json.dumps(doc).encode(), "S/3"), want)
        for line in (b"", b"[1]", b"{", b"\xff"):
            with self.subTest(line=line):
                with self.assertRaises(ValueError):
                    runcli.parse_phase(line, "S/3")

    def test_missing_binary(self):
        cli = runcli.RunCli(self.settings(), {}, run_bin=os.path.join(self.tmp, "none"))
        with self.assertRaises(runcli.RunError):
            cli.reject("S/1", "x")
        with self.assertRaises(runcli.RunError):
            cli.show("S", "other")


class StepInterruptAvailableTest(helpers.TmpDirCase):
    def test_follows_a_readable_process_stat(self):
        probe = os.path.join(self.tmp, "stat")
        with mock.patch.object(runcli, "PROC_STAT_PROBE", probe):
            self.assertFalse(runcli.step_interrupt_available())
            with open(probe, "w") as handle:
                handle.write("1 (x) S")
            self.assertTrue(runcli.step_interrupt_available())

    def test_linux_process_stat_probe(self):
        with mock.patch.object(runcli, "PROC_STAT_PROBE", "/proc/self/stat"):
            self.assertEqual(runcli.step_interrupt_available(),
                             os.access("/proc/self/stat", os.R_OK))


class PauseLockTest(helpers.TmpDirCase):
    def test_pause_lock_is_exclusive_and_leaves_no_file(self):
        entered = []

        def contender():
            with runcli.pause_lock(self.tmp):
                entered.append(True)

        other = threading.Thread(target=contender)
        with runcli.pause_lock(self.tmp):
            other.start()
            other.join(0.2)
            self.assertTrue(other.is_alive())
            self.assertEqual(entered, [])
        other.join(5)
        self.assertFalse(other.is_alive())
        self.assertEqual(entered, [True])
        self.assertEqual(os.listdir(self.tmp), [])

    def test_pause_lock_requires_the_hold_dir(self):
        with self.assertRaises(FileNotFoundError):
            with runcli.pause_lock(os.path.join(self.tmp, "missing")):
                pass


if __name__ == "__main__":
    unittest.main()
