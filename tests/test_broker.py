import fcntl
import json
import os
import socket
import struct
import threading
import time
import unittest
from unittest import mock

import helpers
import config
import broker
import ctl
import runcli
import tmuxctl
from protocol import MAX_REQUEST_BYTES

TOKEN = "tok-123"
# The shipped grace period, captured before any test patches it.
REAL_PHASE_GRACE = broker.PHASE_GRACE
# Seconds the fake run waits before its phase events (beyond the old
# 0.3 s grace period, within the shipped one).
PHASE_DELAY = 0.5
# An interactive START card; the END card is auto-confirmed.
CARD_START = json.dumps([{"phase": "waiting", "card": "start"}, {"phase": "running"},
                         {"phase": "done"}])


class BrokerCase(helpers.TmpDirCase):
    def start(self, mode="accept", allowed_uid=None, env=None, startup=False, select=None,
              step_focus=None, end_focus=None, **settings):
        """Start a broker; focus calls record `run`/`agent`, `step`/`step+` (fronted) and `end`."""
        for name in ("rw", "hold", "work"):
            os.mkdir(os.path.join(self.tmp, name), 0o700)
        self.log = os.path.join(self.tmp, "log")
        self.hold_dir = os.path.join(self.tmp, "hold")
        self.sock = os.path.join(self.tmp, "rw", "s.sock")
        s = config.defaults()
        s.update(settings)
        cli = runcli.RunCli(s, dict({"FAKE_RUN_PHASES": CARD_START}, **(env or {}),
                                 FAKE_RUN_LOG=self.log, FAKE_RUN_MODE=mode),
                            runcli.hold_path(self.hold_dir),
                            run_bin=helpers.make_fake_run(self.tmp))
        self.windows = []
        self.states = []
        self.bells = []
        self.pauses = []
        self.broker = broker.Broker("S", TOKEN, self.sock, cli, s,
                                    os.path.join(self.tmp, "work"),
                                    select or self.windows.append, allowed_uid,
                                    set_state=lambda w, s: self.states.append((w, s)),
                                    ring=self.bells.append, startup_attention=startup,
                                    mark_pause=self.pauses.append,
                                    step_focus=step_focus or (lambda fronted: self.windows.append(
                                        "step+" if fronted else "step")),
                                    end_focus=end_focus or (lambda: self.windows.append("end")))
        self.shown = []
        patcher = mock.patch.object(broker, "print_script", new=self.record_script)
        patcher.start()
        self.addCleanup(patcher.stop)
        grace = mock.patch.object(broker, "PHASE_GRACE", 60)
        grace.start()
        self.addCleanup(grace.stop)
        self.broker.bind()
        thread = threading.Thread(target=self.broker.serve_forever)
        thread.start()
        self.addCleanup(self.broker.close)
        self.addCleanup(thread.join)
        self.addCleanup(self.broker.shutdown)

    def record_script(self, script, label, python=False):
        """Record the shown block with the windows and run calls seen so far."""
        self.shown.append((label, script, python, list(self.windows),
                           [row["args"][0] for row in self.rows()]))

    def call(self, **req):
        req.setdefault("token", TOKEN)
        req.setdefault("action", "run")
        if req["action"] == "run":
            req.setdefault("script", "echo hi")
        return self.raw(json.dumps(req).encode() + b"\n")

    def raw(self, data):
        with socket.socket(socket.AF_UNIX) as conn:
            conn.settimeout(10)
            conn.connect(self.sock)
            conn.sendall(data)
            buf = b""
            while not buf.endswith(b"\n"):
                chunk = conn.recv(65536)
                if not chunk:
                    break
                buf += chunk
        return json.loads(buf)

    def phases(self, *items, grace=60, select=None, step_focus=None, end_focus=None):
        self.start(env={"FAKE_RUN_PHASES": json.dumps(list(items)),
                        "FAKE_RUN_SLEEP": str(PHASE_DELAY)},
                   focus="auto", bell_confirm="on", select=select, step_focus=step_focus,
                   end_focus=end_focus)
        with mock.patch.object(broker, "PHASE_GRACE", grace):
            self.assertEqual(self.call()["outcome"], "ok")

    def rows(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as handle:
            return [json.loads(line) for line in handle]


class BrokerTest(BrokerCase):
    def test_accept_flow(self):
        self.start(focus="auto")
        res = self.call()
        self.assertEqual((res["ok"], res["outcome"], res["output"], res["prompt"]),
                         (True, "ok", "hello", None))
        propose, execute = self.rows()
        self.assertIn("--propose", propose["args"])
        self.assertEqual(propose["stdin"], "echo hi")
        self.assertEqual(execute["args"], ["--expect-sha256", "abc123", "--json-out",
                                           execute["args"][3], "S/3"])
        self.assertEqual(self.windows, ["run", "step+", "end"])
        self.assertEqual(execute["env"]["RUN_BLOCK_HANDOFF"], "tool")

    def test_script_shown_before_execute(self):
        cases = ({}, "S/3", False), ({"fix_target": "3"}, "--fix S/3", True)
        self.start(focus="auto")
        for req, label, python in cases:
            with self.subTest(label=label):
                del self.windows[:]
                self.shown.clear()
                before = len(self.rows())
                self.call(script="echo shown\n", **req)
                self.assertEqual(self.shown, [(label, "echo shown\n", python, [],
                                               [r["args"][0] for r in self.rows()[:before + 1]])])
                self.assertIn("--propose", self.rows()[before]["args"])
                self.assertEqual(len(self.rows()), before + 2)
                self.assertEqual(self.rows()[-1]["args"][0] == "--fix", python)

    def check_step(self, proposed, doc_step, expected):
        self.start(env={"FAKE_RUN_PROPOSE_STEP": proposed, "FAKE_RUN_DOC_STEP": doc_step})
        res = self.call()
        self.assertEqual((res["step"], res["output"]),
                         (expected, "result of " + doc_step))

    def test_result_step_comes_from_document(self):
        self.check_step("S/3", "S/4_1", "S/4_1")

    def test_result_step_without_session_prefix(self):
        self.check_step("S/3", "4", "S/4")

    def test_archived_session_result_belongs_to_new_step(self):
        self.check_step("S/1", "S/2", "S/2")

    def test_socket_permissions(self):
        self.start()
        self.assertEqual(os.stat(self.sock).st_mode & 0o777, 0o600)

    def test_rejects_insecure_directory(self):
        os.mkdir(os.path.join(self.tmp, "open"), 0o755)
        b = broker.Broker("S", TOKEN, os.path.join(self.tmp, "open", "s"), None,
                          config.defaults(), self.tmp)
        with self.assertRaises(runcli.RunError):
            b.bind()

    def test_prompt_returned_separately(self):
        self.start("prompt")
        res = self.call()
        self.assertEqual((res["output"], res["prompt"]), ("hello", "please continue"))
        self.assertNotIn("tool_result", res)

    def check_not_run(self, mode, outcome):
        self.start(mode)
        res = self.call()
        self.assertEqual(res["outcome"], outcome)
        self.assertIn("NOT RUN", res["output"])

    def test_human_reject(self):
        self.check_not_run("reject", "not-run")

    def test_abort(self):
        self.check_not_run("abort", "aborted")

    def test_missing_result_file_rejects(self):
        self.start("missing", focus="auto")
        res = self.call()
        self.assertEqual((res["ok"], res["outcome"]), (True, "not-run"))
        self.assertIn("NOT RUN", res["output"])
        self.assertTrue(any("--reject" in r["args"] for r in self.rows()))
        self.assertEqual(self.windows, ["run", "step+", "end"])

    def test_forbidden_fields_never_reach_run(self):
        self.start()
        for key in ("sandbox", "workdir", "approve_cmd", "config"):
            with self.subTest(key=key):
                res = self.call(**{key: "x"})
                self.assertFalse(res["ok"])
                self.assertIn("forbidden", res["error"])
        self.assertFalse(self.call(action="settings")["ok"])
        self.assertEqual(self.rows(), [])

    def test_bad_token(self):
        self.start()
        for token in ("wrong", "", 5):
            with self.subTest(token=token):
                self.assertEqual(self.call(token=token)["error"], "unauthorized")
        self.assertEqual(self.raw(b"garbage\n")["error"], "unauthorized")
        self.assertEqual(self.rows(), [])

    def test_wrong_peer_uid(self):
        self.start(allowed_uid=os.getuid() + 1)
        self.assertEqual(self.call()["error"], "forbidden peer")
        self.assertEqual(self.rows(), [])

    def test_wrong_peer_uid_reply_survives_late_or_large_request(self):
        """The broker waits for the request, so a late or large write still gets the reply."""
        self.start(allowed_uid=os.getuid() + 1)
        req = json.dumps({"token": TOKEN, "action": "run", "script": "echo hi"}).encode()
        for name, data in (("late", req + b"\n"),
                           ("oversized", b"x" * (MAX_REQUEST_BYTES + 1) + b"\n")):
            with self.subTest(name=name):
                with socket.socket(socket.AF_UNIX) as conn:
                    conn.settimeout(10)
                    conn.connect(self.sock)
                    time.sleep(0.2)
                    conn.sendall(data)
                    with conn.makefile("rb") as stream:
                        reply = stream.readline()
                self.assertEqual(json.loads(reply)["error"], "forbidden peer")
        self.assertEqual(self.rows(), [])

    def test_failed_peer_lookup_rejects_only_that_connection(self):
        self.start()
        for error in (OSError("gone"), struct.error("short")):
            with self.subTest(error=type(error).__name__):
                with mock.patch.object(self.broker, "_peer_uid", side_effect=error):
                    self.assertEqual(self.call()["error"], "forbidden peer")
                self.assertEqual(self.call()["outcome"], "ok")

    def test_unsupported_platform_fails_at_bind(self):
        with mock.patch.object(broker, "peer_uid_reader", return_value=None):
            with self.assertRaisesRegex(runcli.RunError, "peer UID check is not supported"):
                self.start()
        self.assertFalse(os.path.exists(self.sock))

    def test_cross_session_fix_target(self):
        self.start()
        self.assertIn("another session", self.call(fix_target="other/2")["error"])
        self.assertEqual(self.rows(), [])
        res = self.call(fix_target="S/3")
        self.assertTrue(res["ok"])
        propose, execute = self.rows()
        self.assertEqual(propose["args"][propose["args"].index("--fix-target") + 1], "S/3")
        self.assertEqual(execute["args"][0], "--fix")
        self.assertEqual(res["step"], "S/3_1")

    def test_output_capped(self):
        self.start("big", tool_result_max_bytes=300)
        out = self.call()["output"]
        self.assertLessEqual(len(out.encode()), 300)
        self.assertTrue(out.endswith("[output truncated]"))

    def test_oversized_request(self):
        self.start()
        for _ in range(5):
            with self.subTest():
                res = self.raw(b'{"token":"%s","x":"' % TOKEN.encode()
                               + b"a" * (broker.MAX_REQUEST_BYTES + 10) + b'"}\n')
                self.assertFalse(res["ok"])
                self.assertEqual(res["error"], "request too large")
        self.assertEqual(self.rows(), [])

    def test_limit_sized_request_with_trailing_bytes(self):
        self.start()
        head = b'{"token":"%s","action":"run","x":"' % TOKEN.encode()
        pad = broker.MAX_REQUEST_BYTES - len(head) - 2
        line = head + b"a" * pad + b'"}'
        self.assertEqual(len(line), broker.MAX_REQUEST_BYTES)
        res = self.raw(line + b"\n" + b"extra")
        self.assertNotEqual(res.get("error"), "request too large")

    def test_reasoning_sanitized_to_file(self):
        self.start()
        self.call(reasoning="think \x1b[31mred\x1b[0m\x07 done")
        self.assertEqual(self.rows()[0]["reasoning"], "think red done")

    def test_error_has_no_traceback(self):
        self.start()
        self.broker.cli.run_bin = os.path.join(self.tmp, "missing")
        res = self.call()
        self.assertFalse(res["ok"])
        self.assertNotIn("Traceback", res["error"])

    def test_done_action(self):
        self.start()
        self.assertTrue(self.call(action="done", note="finished", report="full")["ok"])
        args = self.rows()[0]["args"]
        self.assertIn("--no-archive", args)
        self.assertIn("--report-file", args)
        marker = os.path.join(self.tmp, "work", "completed")
        self.assertTrue(os.path.exists(marker))
        self.call()
        self.assertFalse(os.path.exists(marker))


class BrokerResumeTest(BrokerCase):
    def pending(self, steps, texts=None, mode="accept", **settings):
        env = {"FAKE_RUN_STEPS": json.dumps(steps),
               "FAKE_RUN_STEP_TEXT": json.dumps(texts or {})}
        if steps and steps[-1].get("outcome") == "proposed":
            env["FAKE_RUN_DOC_STEP"] = "S/" + steps[-1]["step"]
        self.start(mode=mode, env=env, **settings)
        return self.call(action="resume")

    def test_pending_step_is_shown_again_and_returned(self):
        steps = [{"step": "1", "outcome": "ok"},
                 {"step": "2", "outcome": "proposed", "proposed_sha256": "def456",
                  "fix_target": None}]
        res = self.pending(steps, {"S/2/script": "echo two\n"}, focus="auto")
        self.assertEqual(res, {"ok": True, "outcome": "ok", "step": "S/2",
                               "output": "result of S/2", "prompt": None})
        listing, script, execute = (row["args"] for row in self.rows())
        self.assertEqual((listing, script), (["--show", "S", "--json"],
                                             ["--show", "S/2", "--script"]))
        self.assertEqual(execute, ["--expect-sha256", "def456", "--json-out", execute[3],
                                   "S/2"])
        self.assertEqual([s[:3] for s in self.shown], [("S/2", "echo two\n", False)])
        self.assertEqual(self.windows, ["run", "step+", "end"])
        self.assertEqual(self.states, [("run", "running"), ("run", "confirm"),
                                       ("run", "running"), ("run", "")])

    def test_pending_fix_step_uses_fix_form(self):
        steps = [{"step": "1", "outcome": "failed"},
                 {"step": "1_1", "outcome": "proposed", "proposed_sha256": "f00",
                  "fix_target": "1"}]
        res = self.pending(steps, {"S/1_1/script": "text = text\n"})
        self.assertEqual(res["step"], "S/1_1")
        self.assertEqual(self.rows()[-1]["args"][:3], ["--fix", "--expect-sha256", "f00"])
        self.assertEqual([s[:3] for s in self.shown], [("--fix S/1", "text = text\n", True)])

    def test_pending_step_without_result_is_rejected(self):
        steps = [{"step": "4", "outcome": "proposed", "proposed_sha256": "abc"}]
        res = self.pending(steps, {"S/4/script": "echo\n"}, mode="missing")
        self.assertEqual((res["outcome"], res["output"]),
                         ("not-run", "[S/4] NOT RUN: rejected"))
        self.assertEqual(self.rows()[-1]["args"][:2], ["--reject", "S/4"])

    def check_nothing_pending(self, steps):
        self.assertEqual(self.pending(steps), {"ok": True, "step": ""})
        self.assertEqual([r["args"] for r in self.rows()], [["--show", "S", "--json"]])
        self.assertEqual((self.windows, self.states, self.shown), ([], [], []))

    def test_new_session_has_nothing_pending(self):
        self.check_nothing_pending([])

    def test_older_proposed_step_is_not_reissued(self):
        self.check_nothing_pending([{"step": "1", "outcome": "proposed",
                                     "proposed_sha256": "a"},
                                    {"step": "2", "outcome": "ok"}])

    def test_unreadable_step_list_is_nothing_pending(self):
        self.start(env={"FAKE_RUN_MISSING": "S"})
        self.assertEqual(self.call(action="resume"), {"ok": True, "step": ""})

    def test_resume_runs_once_per_launch(self):
        steps = [{"step": "2", "outcome": "proposed", "proposed_sha256": "abc"}]
        self.pending(steps, {"S/2/script": "echo\n"})
        count = len(self.rows())
        self.assertEqual(self.call(action="resume"), {"ok": True, "step": ""})
        self.assertEqual(len(self.rows()), count)

    def test_pending_step_without_hash_is_an_error(self):
        res = self.pending([{"step": "2", "outcome": "proposed"}], {"S/2/script": "x\n"})
        self.assertEqual(res, {"ok": False, "error": "pending step S/2 has no proposed hash"})
        self.assertEqual(self.shown, [])

    def test_resume_takes_no_other_fields(self):
        self.start()
        res = self.call(action="resume", script="echo hi")
        self.assertEqual(res, {"ok": False, "error": "forbidden field: 'script'"})
        self.assertEqual(self.rows(), [])


class HoldLifecycleTest(BrokerCase):
    def hold_file(self):
        return runcli.hold_path(self.hold_dir)

    def test_hold_file_env_in_host_dir_and_removed(self):
        self.start("holdkey")
        self.call()
        execute = self.rows()[1]
        self.assertEqual(execute["env"]["RUN_BLOCK_AUTO_CONFIRM_HOLD_FILE"], self.hold_file())
        self.assertTrue(self.hold_file().startswith(self.hold_dir))
        self.assertFalse(execute["hold_exists"])  # key pressed mid-step
        self.assertFalse(os.path.exists(self.hold_file()))

    def test_no_hold_file_when_not_requested(self):
        self.start()
        self.call()
        self.assertFalse(self.rows()[1]["hold_exists"])

    def test_sticky_keeps_hold(self):
        self.start()
        open(runcli.sticky_path(self.hold_dir), "w").close()
        self.call()
        self.assertTrue(self.rows()[1]["hold_exists"])
        self.assertTrue(os.path.exists(self.hold_file()))
        self.call()
        os.unlink(runcli.sticky_path(self.hold_dir))
        self.call()
        self.assertFalse(os.path.exists(self.hold_file()))

    def request_pause(self):
        open(self.hold_file(), "w").close()
        with open(runcli.pause_path(self.hold_dir), "w") as handle:
            handle.write(runcli.PAUSE_OWN)

    def pause_marker(self):
        with open(runcli.pause_path(self.hold_dir)) as handle:
            return handle.read()

    def pause_lock_held(self):
        fd = os.open(self.hold_dir, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        finally:
            os.close(fd)
        return False

    def test_pause_hint_is_marked_under_the_pause_lock(self):
        self.start()
        self.assertFalse(self.pause_lock_held())
        held = []
        tmux = mock.Mock()
        tmux.mark_pause.side_effect = lambda on: held.append((on, self.pause_lock_held()))
        self.assertTrue(ctl.set_hold(self.hold_dir, tmux))
        self.assertFalse(ctl.set_hold(self.hold_dir, tmux))
        self.assertEqual(held, [(True, True), (False, True)])
        self.broker.mark_pause = lambda on: held.append((on, self.pause_lock_held()))
        self.broker._pause_served()
        self.assertEqual(len(held), 2)
        self.request_pause()
        self.broker._pause_served()
        self.assertEqual(held[2:], [(False, True)])
        self.assertFalse(os.path.exists(runcli.pause_path(self.hold_dir)))
        self.assertFalse(self.pause_lock_held())

    def test_pause_request_stays_from_start_card_to_end_card(self):
        self.start()
        self.request_pause()
        for card in ("start", None):
            with self.subTest(card=card):
                broker.CardPhase(self.broker)._wait(focus=False, card=card)
                self.assertEqual(self.pause_marker(), runcli.PAUSE_SERVED)
                self.assertTrue(os.path.exists(self.hold_file()))
                self.assertEqual(self.pauses, [])
        broker.CardPhase(self.broker)._wait(focus=False, card="end")
        self.assertFalse(os.path.exists(runcli.pause_path(self.hold_dir)))
        self.assertTrue(os.path.exists(self.hold_file()))
        self.assertEqual(self.pauses, [False])
        broker.CardPhase(self.broker)._wait(focus=False, card="end")
        self.assertEqual(self.pauses, [False])

    def test_pause_started_swaps_the_marker_atomically(self):
        self.start()
        self.request_pause()
        before = sorted(os.listdir(self.hold_dir))
        seen = []
        real_replace = os.replace

        def replace(src, dst):
            seen.append(self.pause_marker())
            real_replace(src, dst)

        with mock.patch.object(broker.os, "replace", side_effect=replace):
            self.broker._pause_started()
        self.assertEqual(seen, [runcli.PAUSE_OWN])
        self.assertEqual(self.pause_marker(), runcli.PAUSE_SERVED)
        self.assertEqual(sorted(os.listdir(self.hold_dir)), before)

    def test_pause_started_keeps_marker_absent_and_leaves_no_temp(self):
        self.start()
        before = sorted(os.listdir(self.hold_dir))
        self.broker._pause_started()
        self.assertFalse(os.path.exists(runcli.pause_path(self.hold_dir)))
        self.assertEqual(sorted(os.listdir(self.hold_dir)), before)
        self.request_pause()
        before = sorted(os.listdir(self.hold_dir))
        with mock.patch.object(broker.os, "replace", side_effect=OSError("boom")):
            with self.assertRaises(OSError):
                self.broker._pause_started()
        self.assertEqual(self.pause_marker(), runcli.PAUSE_OWN)
        self.assertEqual(sorted(os.listdir(self.hold_dir)), before)

    def test_pause_started_defers_a_concurrent_cancel_past_the_swap(self):
        self.start()
        self.request_pause()
        before = sorted(os.listdir(self.hold_dir))
        tmux = mock.Mock()
        result = []
        cancel = threading.Thread(target=lambda: result.append(
            ctl.set_hold(self.hold_dir, tmux)))
        real_exists = os.path.exists
        marker = runcli.pause_path(self.hold_dir)

        def exists(path):
            found = real_exists(path)
            if path == marker and cancel.ident is None:
                cancel.start()
                cancel.join(0.2)
                self.assertTrue(cancel.is_alive())
            return found

        with mock.patch.object(broker.os.path, "exists", side_effect=exists):
            self.broker._pause_started()
        cancel.join(5)
        self.assertFalse(cancel.is_alive())
        self.assertEqual(result, [True])
        tmux.mark_pause.assert_called_once_with(True)
        self.assertEqual(self.pause_marker(), runcli.PAUSE_SERVED)
        self.assertTrue(os.path.exists(self.hold_file()))
        self.assertEqual(sorted(os.listdir(self.hold_dir)), before)

    def test_pause_started_waits_for_a_cancel_and_keeps_its_removal(self):
        self.start()
        self.request_pause()
        expected = sorted(set(os.listdir(self.hold_dir))
                          - {runcli.PAUSE_NAME, runcli.HOLD_NAME})
        tmux = mock.Mock()
        started = threading.Thread(target=self.broker._pause_started)
        with runcli.pause_lock(self.hold_dir):
            started.start()
            started.join(0.2)
            self.assertTrue(started.is_alive())
            os.unlink(runcli.pause_path(self.hold_dir))
            os.unlink(self.hold_file())
        started.join(5)
        self.assertFalse(started.is_alive())
        self.assertEqual(sorted(os.listdir(self.hold_dir)), expected)
        self.assertTrue(ctl.set_hold(self.hold_dir, tmux))
        self.assertEqual(self.pause_marker(), runcli.PAUSE_OWN)

    def test_start_card_does_not_recreate_a_canceled_request(self):
        self.start()
        broker.CardPhase(self.broker)._wait(focus=False, card="start")
        self.assertFalse(os.path.exists(runcli.pause_path(self.hold_dir)))
        self.assertEqual(self.pauses, [])

    def test_pause_request_ends_with_its_step(self):
        self.start("missing")
        self.call()
        self.assertEqual(self.pauses, [])
        for served in (False, True):
            with self.subTest(served=served):
                self.request_pause()
                if served:
                    broker.CardPhase(self.broker)._wait(focus=False, card="start")
                self.call()
                self.assertFalse(os.path.exists(runcli.pause_path(self.hold_dir)))
                self.assertFalse(os.path.exists(self.hold_file()))
                self.assertEqual(self.pauses[-1], False)
        self.assertEqual(self.pauses, [False, False])

    def test_hold_removed_when_run_dies(self):
        self.start("missing")
        open(self.hold_file(), "w").close()
        self.call()
        self.assertFalse(os.path.exists(self.hold_file()))


class StepPidTest(BrokerCase):
    def step_pid(self):
        return runcli.step_pid_path(self.hold_dir)

    def run_recorded(self, mode):
        """One step; the fake `run` reports the step-pid content it saw while running."""
        self.start(mode, env={"FAKE_RUN_STEP_PID": "1"})
        res = self.call()
        execute = self.rows()[1]
        pid, start = (int(x) for x in execute["step_pid"].split())
        self.assertEqual(pid, execute["pid"])
        self.assertIsInstance(start, int)
        self.assertFalse(os.path.exists(self.step_pid()))
        return res

    @helpers.requires_proc
    def test_step_pid_while_a_step_succeeds(self):
        self.assertEqual(self.run_recorded("accept")["outcome"], "ok")

    @helpers.requires_proc
    def test_step_pid_while_a_step_fails_without_a_document(self):
        res = self.run_recorded("missing")
        self.assertEqual(res["outcome"], "not-run")
        self.assertIn("--reject", self.rows()[2]["args"])

    @helpers.requires_proc
    def test_interrupted_result_passes_through_unchanged(self):
        res = self.run_recorded("interrupted")
        self.assertEqual((res["outcome"], res["output"]), ("interrupted", "partial\n"))
        self.assertEqual(len(self.rows()), 2)

    def test_step_pid_removed_when_the_run_call_raises(self):
        self.start()
        seen = []

        def execute(ref, sha, path, fix, on_start=None, on_phase=None):
            on_start(os.getpid())
            seen.append(os.path.exists(self.step_pid()))
            raise error
        with mock.patch.object(self.broker.cli, "execute", side_effect=execute):
            for error, message in ((RuntimeError("boom"), "internal error"),
                                   (runcli.RunError("cannot execute run"), "cannot execute run")):
                with self.subTest(error=type(error).__name__):
                    self.assertEqual(self.call(), {"ok": False, "error": message})
                    self.assertFalse(os.path.exists(self.step_pid()))
        self.assertEqual(seen, [True, True])

    def test_step_runs_when_step_pid_cannot_be_written(self):
        self.start()
        with mock.patch.object(broker, "write_step_pid", side_effect=OSError("full")):
            self.assertEqual(self.call()["outcome"], "ok")
        self.assertFalse(os.path.exists(self.step_pid()))


class BrokerAttentionTest(BrokerCase):
    def test_manual_focus_never_selects_a_window(self):
        self.start(focus="manual", env={"FAKE_RUN_COMPLETED": "completed"})
        self.assertTrue(self.call()["ok"])
        self.assertEqual(self.windows, [])
        self.assertIn(("run", "confirm"), self.states)

    def test_live_focus_value_wins_over_launch_value(self):
        self.start(focus="auto")
        runcli.write_option(self.hold_dir, "focus", "manual")
        self.assertTrue(self.call()["ok"])
        self.assertEqual(self.windows, [])
        runcli.write_option(self.hold_dir, "focus", "auto")
        self.assertTrue(self.call()["ok"])
        self.assertEqual(self.windows, ["run", "step+", "end"])

    def test_focus_lock_keeps_the_view_until_removed(self):
        self.start(focus="auto")
        runcli.write_option(self.hold_dir, "lock", "agent")
        self.assertTrue(self.call()["ok"])
        self.assertEqual(self.windows, [])
        self.assertIn(("run", "confirm"), self.states)
        runcli.clear_lock(self.hold_dir)
        self.assertTrue(self.call()["ok"])
        self.assertEqual(self.windows, ["run", "step+", "end"])

    def test_step_states_in_order_and_cleared(self):
        self.start()
        self.call()
        self.assertEqual(self.states, [("run", "running"), ("run", "confirm"),
                                       ("run", "running"), ("run", "")])

    def test_each_waiting_card_rings_and_the_focus_follows_the_active_side(self):
        self.phases({"phase": "waiting", "card": "start"}, {"phase": "running"},
                    {"phase": "waiting", "card": "end"}, {"phase": "done"})
        self.assertEqual(self.states, [("run", "running"), ("run", "confirm"),
                                       ("run", "running"), ("run", "confirm"),
                                       ("run", "running"), ("run", "")])
        self.assertEqual(self.bells, ["run", "run"])
        self.assertEqual(self.windows, ["run", "step+", "run", "end"])

    def card_phase(self, between=None, **options):
        """Report a waiting START card and its confirmation; return the selected windows."""
        self.start(focus="auto")
        for name, value in options.items():
            runcli.write_option(self.hold_dir, name, value)
        phase = broker.CardPhase(self.broker)
        phase.report("waiting", "start")
        if between:
            between()
        phase.report("running", None)
        return self.windows

    def test_confirmation_returns_only_the_focus_its_card_took(self):
        for options in ({"focus": "manual"}, {"lock": "agent"}):
            with self.subTest(options=options):
                self.setUp()
                self.assertEqual(self.card_phase(**options), [])

    def test_lock_after_the_card_keeps_the_run_window(self):
        self.assertEqual(self.card_phase(
            between=lambda: runcli.write_option(self.hold_dir, "lock", "run")), ["run"])

    def test_auto_confirmed_cards_keep_label_and_bell_but_follow_the_step(self):
        self.phases({"phase": "running"}, {"phase": "done"})
        self.assertEqual(self.states, [("run", "running"), ("run", "")])
        self.assertEqual((self.bells, self.windows), ([], ["step", "end"]))

    def test_call_end_follows_manual_focus_and_lock(self):
        for name, value in (("focus", "manual"), ("lock", "agent")):
            with self.subTest(option=name):
                self.setUp()
                self.start(focus="auto")
                with broker.CardPhase(self.broker) as phase:
                    phase.report("running", None)
                    runcli.write_option(self.hold_dir, name, value)
                self.assertEqual(self.windows, ["step"])

    def test_foreign_ref_and_invalid_line_are_ignored(self):
        self.phases({"phase": "waiting", "card": "start", "ref": "S/9"}, "garbage",
                    {"phase": "waiting", "card": "end"})
        self.assertEqual(self.states, [("run", "running"), ("run", "")])
        self.assertEqual((self.bells, self.windows), ([], []))

    def test_without_events_waiting_is_assumed_after_grace(self):
        """The fallback labels and rings but keeps focus: the card may be auto-confirmed."""
        self.phases(grace=0.05)
        self.assertEqual(self.states, [("run", "running"), ("run", "confirm"),
                                       ("run", "running"), ("run", "")])
        self.assertEqual((self.bells, self.windows), (["run"], []))

    def test_event_within_real_grace_prevents_fallback(self):
        """An event delayed past a slow run start-up still beats the fallback."""
        self.assertGreater(REAL_PHASE_GRACE, 2 * PHASE_DELAY)
        self.phases({"phase": "running"}, {"phase": "done"}, grace=REAL_PHASE_GRACE)
        self.assertEqual(self.states, [("run", "running"), ("run", "")])
        self.assertEqual((self.bells, self.windows), ([], ["step", "end"]))

    def test_late_events_still_update_the_label_and_the_focus(self):
        self.phases({"phase": "running"}, {"phase": "done"}, grace=0.05)
        self.assertEqual(self.states, [("run", "running"), ("run", "confirm"),
                                       ("run", "running"), ("run", "")])
        self.assertEqual(self.windows, ["step", "end"])

    def test_reopen_shows_confirm(self):
        self.start(env={"FAKE_RUN_COMPLETED": "completed"})
        self.call()
        self.assertEqual(self.states.count(("run", "confirm")), 2)

    def test_bells_follow_settings(self):
        for confirm, reply, want in (("off", "off", []), ("on", "off", ["run"]),
                                     ("off", "on", ["agent"]), ("on", "on", ["run", "agent"])):
            with self.subTest(confirm=confirm, reply=reply):
                self.setUp()
                self.start(bell_confirm=confirm, bell_reply=reply)
                self.call()
                self.call(action="state", state="reply")
                self.assertEqual(self.bells, want)

    def test_running_never_rings(self):
        self.start(bell_confirm="off", bell_reply="on")
        self.call()
        self.assertEqual(self.bells, [])
        self.assertIn(("run", "running"), self.states)

    def test_reply_state_is_set_once_and_cleared(self):
        self.start(bell_reply="on")
        for _ in range(2):
            self.assertEqual(self.call(action="state", state="reply"), {"ok": True})
        self.assertEqual((self.states, self.bells), ([("agent", "reply")], ["agent"]))
        self.call(action="state", state="idle")
        self.assertEqual(self.states[-1], ("agent", ""))

    def test_reply_takes_focus_once_per_reply(self):
        self.start(focus="auto")
        for state, want in (("reply", ["agent"]), ("reply", ["agent"]), ("idle", ["agent"]),
                            ("reply", ["agent", "agent"])):
            self.call(action="state", state=state)
            self.assertEqual(self.windows, want)

    def test_reply_keeps_the_view_with_manual_focus_or_lock(self):
        for option, value in (("focus", "manual"), ("lock", "run")):
            with self.subTest(option=option):
                self.setUp()
                self.start(focus="auto")
                runcli.write_option(self.hold_dir, option, value)
                self.call(action="state", state="reply")
                self.assertEqual(self.windows, [])
                self.assertEqual(self.states, [("agent", "reply")])

    def test_working_never_rings_or_takes_focus_until_reply(self):
        self.start(focus="auto", bell_confirm="on", bell_reply="on")
        self.call(action="state", state="working")
        self.assertEqual((self.states, self.bells, self.windows),
                         ([("agent", "working")], [], []))
        self.call()
        self.call(action="state", state="reply")
        agent = [s for s in self.states if s[0] == "agent"]
        self.assertEqual(agent, [("agent", "working"), ("agent", "reply")])
        self.assertEqual(self.bells.count("agent"), 1)
        self.assertEqual(self.windows, ["run", "step+", "end", "agent"])
        self.call(action="state", state="working")
        self.assertEqual(self.states[-1], ("agent", "working"))
        self.assertEqual(self.bells.count("agent"), 1)
        self.assertEqual(self.windows, ["run", "step+", "end", "agent"])
        self.call(action="state", state="idle")
        self.assertEqual(self.states[-1], ("agent", ""))

    def test_reply_state_cleared_by_next_request(self):
        self.start()
        self.call(action="state", state="reply")
        self.call()
        self.assertEqual(self.states[:2], [("agent", "reply"), ("agent", "")])
        self.call(action="state", state="reply")
        self.call(action="done", note="n")
        self.assertEqual(self.states.count(("agent", "")), 2)

    def test_state_action_validation(self):
        self.start()
        cases = (({"state": "auto_start"}, "invalid state"), ({"state": 1}, "invalid state"),
                 ({}, "invalid state"), ({"state": "idle", "script": "x"}, "forbidden field"),
                 ({"state": "reply", "token": "bad"}, "unauthorized"))
        for extra, error in cases:
            with self.subTest(extra=extra):
                res = self.call(action="state", **extra)
                self.assertFalse(res["ok"])
                self.assertIn(error, res["error"])
        self.assertEqual(self.states, [])

    def test_startup_attention_until_agent_reports(self):
        self.start(startup=True, bell_confirm="on")
        self.assertEqual((self.states, self.bells), ([("agent", "confirm")], ["agent"]))
        self.call(action="state", state="idle")
        self.assertEqual(self.states[-1], ("agent", ""))

    def test_startup_attention_cleared_by_first_request(self):
        self.start(startup=True)
        self.call()
        self.assertEqual(self.states[:2], [("agent", "confirm"), ("agent", "")])


class BrokerTmuxFocusTest(BrokerCase):
    """Broker focus through `Tmux`: a waiting card, a running step, the call end or a reply."""
    LAYOUTS = (("tabs", None), ("split", {"agent": "%3", "run": "%4"}),
               ("split-shell", {"agent": "%3", "run": "%4", "shell": "%5"}))

    def tmux_calls(self):
        log = os.path.join(self.tmp, "tmux.log")
        if not os.path.exists(log):
            return []
        with open(log) as handle:
            return [json.loads(line)[2:] for line in handle]

    def each_layout(self, check):
        for layout, panes in self.LAYOUTS:
            with self.subTest(layout=layout):
                self.setUp()
                tmux = tmuxctl.Tmux("S", helpers.make_stub_tmux(self.tmp), panes)
                check(tmux)

    def focus_calls(self, tmux):
        return {"select": tmux.select, "step_focus": tmux.step_focus,
                "end_focus": tmux.end_focus}

    def test_waiting_card_fronts_run_then_the_step_and_the_call_end_follow(self):
        """Each phase sends its view-checked command; tmux decides by the layout."""
        def check(tmux):
            self.phases({"phase": "waiting", "card": "start"}, {"phase": "running"},
                        {"phase": "done"}, **self.focus_calls(tmux))
            self.assertEqual(self.tmux_calls(), [list(tmux.auto_command("run")),
                                                 list(tmux.step_command(True)),
                                                 list(tmux.end_command())])
        self.each_layout(check)

    def test_reply_fronts_the_agent(self):
        def check(tmux):
            self.start(focus="auto", select=tmux.select)
            self.call(action="state", state="reply")
            self.assertEqual(self.tmux_calls(), [list(tmux.auto_command("agent"))])
        self.each_layout(check)

    def test_auto_confirmed_step_sends_the_step_and_end_commands(self):
        for grace in (60, 0.05):
            def check(tmux):
                self.phases({"phase": "running"}, {"phase": "done"}, grace=grace,
                            **self.focus_calls(tmux))
                self.assertEqual(self.tmux_calls(), [list(tmux.step_command(False)),
                                                     list(tmux.end_command())])
            with self.subTest(grace=grace):
                self.each_layout(check)

    def test_call_without_events_never_fronts_or_scrolls(self):
        def check(tmux):
            self.phases(grace=0.05, **self.focus_calls(tmux))
            self.assertEqual(self.tmux_calls(), [])
        self.each_layout(check)


class BrokerWaitClockTest(BrokerCase):
    def wait(self):
        return runcli.read_wait(self.hold_dir)

    def test_step_request_restarts_the_clock_until_its_result(self):
        self.start()
        runcli.write_wait(self.hold_dir, 1.0)
        seen = []
        with mock.patch.object(self.broker, "run_step",
                               side_effect=lambda req: seen.append(self.wait()) or {"ok": True}):
            self.assertEqual(self.call(), {"ok": True})
        self.assertGreater(seen[0], 1.0)
        self.assertIsNone(self.wait())

    def check_cleared_at_reply(self, **patch):
        self.start()
        at_reply = []
        send = self.broker._reply

        def spy(conn, doc):
            at_reply.append(self.wait())
            send(conn, doc)

        with mock.patch.object(self.broker, "run_step", **patch), \
                mock.patch.object(self.broker, "_reply", side_effect=spy):
            self.call()
        self.assertEqual(at_reply, [None])

    def test_clock_is_cleared_before_the_result_is_sent(self):
        self.check_cleared_at_reply(return_value={"ok": True})

    def test_clock_is_cleared_before_a_failed_result_is_sent(self):
        self.check_cleared_at_reply(side_effect=runcli.RunError("boom"))

    def test_failed_step_request_clears_the_clock(self):
        self.start()
        with mock.patch.object(self.broker, "run_step",
                               side_effect=runcli.RunError("boom")):
            self.assertEqual(self.call(), {"ok": False, "error": "boom"})
        self.assertIsNone(self.wait())

    def test_reply_starts_the_clock_once_until_idle(self):
        self.start()
        self.call(action="state", state="bogus")
        self.assertIsNone(self.wait())
        self.call(action="state", state="reply")
        since = self.wait()
        self.assertIsNotNone(since)
        self.call(action="state", state="reply")
        self.assertEqual(self.wait(), since)
        self.call(action="state", state="idle")
        self.assertIsNone(self.wait())
        self.call(action="state", state="reply")
        self.assertIsNotNone(self.wait())
        self.call(action="state", state="working")
        self.assertIsNone(self.wait())


class BrokerReopenTest(BrokerCase):
    def reopens(self):
        return [r for r in self.rows() if "--reopen" in r["args"]]

    def check_reopened(self, completed):
        self.start(env={"FAKE_RUN_COMPLETED": completed, "FAKE_RUN_DOC_STEP": "S/4"},
                   focus="auto")
        res = self.call()
        self.assertEqual((res["ok"], res["step"], res["output"]),
                         (True, "S/4", "result of S/4"))
        kinds = ["--reopen" if "--reopen" in r["args"] else
                 "--propose" if "--propose" in r["args"] else "exec"
                 for r in self.rows()]
        self.assertEqual(kinds, ["--propose", "--reopen", "--propose", "exec"])
        self.assertEqual(self.windows, ["run", "step+", "end", "run", "step+", "end"])
        self.call()
        self.assertEqual(len(self.reopens()), 1)

    def test_completed_session_is_reopened_once(self):
        self.check_reopened("completed")

    def test_archived_session_is_reopened_once(self):
        self.check_reopened("archived")

    def check_auto_reopen(self, value, want):
        self.start(env={"FAKE_RUN_COMPLETED": "1"}, auto_reopen=value)
        self.call()
        self.assertEqual(self.reopens()[0]["env"]["RUN_BLOCK_AUTO_CONFIRM_REOPEN"], want)

    def test_auto_reopen_on(self):
        self.check_auto_reopen("on", "on")

    def test_auto_reopen_off(self):
        self.check_auto_reopen("off", "off")

    def test_declined_reopen_is_not_run(self):
        self.start(env={"FAKE_RUN_COMPLETED": "1", "FAKE_RUN_REOPEN_DECLINE": "1"})
        res = self.call()
        self.assertEqual((res["ok"], res["outcome"], res["prompt"]),
                         (True, "not-run", None))
        self.assertIn("declined", res["output"])
        self.assertEqual(len(self.reopens()), 1)
        self.assertEqual(len(self.rows()), 2)

    def test_active_session_never_reopens(self):
        self.start()
        self.call()
        self.assertEqual(self.reopens(), [])


class AutoLimitTest(BrokerCase):
    def sticky(self):
        return os.path.exists(runcli.sticky_path(self.hold_dir))

    def held(self):
        return [r["hold_exists"] for r in self.rows() if "--json-out" in r["args"]
                and "--propose" not in r["args"]]

    def steps(self, n):
        for _ in range(n):
            self.call()

    def test_session_options_reach_the_next_step(self):
        self.start()
        self.call()
        runcli.write_option(self.hold_dir, "auto_start", "clean")
        runcli.write_option(self.hold_dir, "auto_end_bytes", 123)
        runcli.write_option(self.hold_dir, "auto_reopen", "on")
        self.call()
        envs = [r["env"] for r in self.rows() if "--propose" in r["args"]]
        self.assertEqual(envs[0]["RUN_BLOCK_AUTO_CONFIRM_START"], "off")
        self.assertEqual(envs[-1]["RUN_BLOCK_AUTO_CONFIRM_START"], "clean")
        self.assertEqual(envs[-1]["RUN_BLOCK_AUTO_CONFIRM_END_BYTES"], "123")
        self.assertEqual(envs[-1]["RUN_BLOCK_AUTO_CONFIRM_REOPEN"], "on")

    def test_limit_zero_never_holds(self):
        self.start(auto_start="clean")
        self.steps(4)
        self.assertFalse(self.sticky())
        self.assertIsNone(runcli.read_auto(self.hold_dir))

    def test_limit_reached_holds_once_and_every_later_step(self):
        self.start(auto_start="clean", auto_max_steps=2)
        self.steps(2)
        self.assertEqual(self.held(), [False, False])
        self.assertTrue(self.sticky())
        self.assertTrue(os.path.exists(runcli.limit_path(self.hold_dir)))
        self.steps(3)
        self.assertEqual(self.held(), [False, False, True, True, True])
        self.assertEqual(runcli.read_auto(self.hold_dir), (2, 2))

    def test_manual_confirmation_does_not_release(self):
        self.start("holdkey", auto_end_bytes=10, auto_max_steps=1)
        self.steps(3)
        self.assertTrue(self.sticky())
        self.assertTrue(os.path.exists(runcli.limit_path(self.hold_dir)))

    def test_sticky_off_resets_and_resumes(self):
        self.start(auto_allow=["docs"], auto_max_steps=2)
        self.steps(2)
        os.unlink(runcli.sticky_path(self.hold_dir))
        os.unlink(runcli.limit_path(self.hold_dir))
        runcli.write_auto(self.hold_dir, 0, 2)
        self.steps(1)
        self.assertFalse(self.sticky())
        self.assertEqual(runcli.read_auto(self.hold_dir), (1, 2))
        self.assertEqual(self.held()[2:], [False])
        self.steps(1)
        self.assertTrue(self.sticky())

    def test_one_shot_hold_resets_counter(self):
        self.start(auto_start="clean", auto_max_steps=3)
        self.steps(2)
        open(runcli.hold_path(self.hold_dir), "w").close()
        self.steps(1)
        self.assertEqual(runcli.read_auto(self.hold_dir), (0, 3))
        self.assertFalse(self.sticky())

    def test_no_counting_without_auto_settings(self):
        self.start(auto_max_steps=1)
        self.steps(3)
        self.assertFalse(self.sticky())
        self.assertIsNone(runcli.read_auto(self.hold_dir))

    def test_bind_starts_from_zero_and_drops_limit_hold(self):
        self.start(auto_start="clean", auto_max_steps=1)
        self.steps(1)
        self.assertTrue(self.sticky())
        self.broker._reset_auto()
        self.assertFalse(self.sticky())
        self.assertEqual(runcli.read_auto(self.hold_dir), (0, 1))

    def test_operator_sticky_survives_reset(self):
        self.start(auto_start="clean", auto_max_steps=1)
        open(runcli.sticky_path(self.hold_dir), "w").close()
        self.broker._reset_auto()
        self.assertTrue(self.sticky())


class FakeConn:
    def __init__(self, raw):
        self.raw = raw
        self.calls = []

    def getsockopt(self, level, option, size):
        self.calls.append((level, option, size))
        return self.raw


class PeerUidTest(unittest.TestCase):
    def test_reader_per_platform(self):
        for platform, reader in (("linux", broker._linux_peer_uid),
                                 ("darwin", broker._darwin_peer_uid),
                                 ("freebsd14", None), ("win32", None)):
            with self.subTest(platform=platform):
                self.assertIs(broker.peer_uid_reader(platform), reader)

    def test_linux_ucred_uid(self):
        conn = FakeConn(struct.pack("3i", 10, 1234, 20))
        with mock.patch.object(broker.socket, "SO_PEERCRED", 17, create=True):
            self.assertEqual(broker._linux_peer_uid(conn), 1234)
        self.assertEqual(conn.calls, [(socket.SOL_SOCKET, 17, struct.calcsize("3i"))])

    def test_darwin_xucred_uid(self):
        raw = struct.pack(broker.XUCRED_FORMAT, 0, 501, 1, *([20] * 16))
        conn = FakeConn(raw)
        self.assertEqual(broker._darwin_peer_uid(conn), 501)
        self.assertEqual(conn.calls, [(0, 1, len(raw))])

    def test_darwin_rejects_unknown_or_short_xucred(self):
        with self.assertRaises(OSError):
            broker._darwin_peer_uid(FakeConn(struct.pack(broker.XUCRED_FORMAT, 7, 501, 0,
                                                          *([0] * 16))))
        with self.assertRaises(struct.error):
            broker._darwin_peer_uid(FakeConn(b"\0\0"))


if __name__ == "__main__":
    unittest.main()
