import io
import json
import os
import unittest
from unittest import mock

import helpers
import config
import replay
import runcli
import scriptview

STEPS = [{"step": "4", "outcome": "ok", "status": "ok (1s)", "fix_target": None},
         {"step": "3_1", "outcome": "failed", "status": "failed (exit 1)",
          "fix_target": "S/3"},
         {"step": "3", "outcome": "ok", "status": "ok (2s)", "fix_target": None},
         {"step": "5", "outcome": "proposed", "status": "proposed (awaiting run)"}]
TEXTS = {"S/3/script": "echo a\n", "S/3/out": "a\n",
         "S/3_1/script": "text = text\n", "S/3_1/out": "b",
         "S/4/script": "echo c\n", "S/4/out": "c\n",
         "S/5/script": "echo d\n", "S/5/out": ""}


class ReplayTest(helpers.TmpDirCase):
    def setUp(self):
        super().setUp()
        self.run = helpers.make_fake_run(self.tmp)
        self.log = os.path.join(self.tmp, "log")

    def cli(self, steps=(), texts=None, **extra):
        base = {"FAKE_RUN_LOG": self.log, "FAKE_RUN_STEPS": json.dumps(list(steps)),
                "FAKE_RUN_STEP_TEXT": json.dumps(texts or {})}
        base.update(extra)
        return runcli.RunCli(config.defaults(), base, run_bin=self.run)

    def replay(self, cli):
        out, err = io.StringIO(), io.StringIO()
        count = replay.replay_log(cli, "S", stream=out, err=err, env={"PATH": ""},
                                  width=60)
        return count, out.getvalue(), err.getvalue()

    def block(self, ref, script):
        top, bottom = scriptview.script_border(ref, 60)
        return "%s\n%s%s\n" % (top, script, bottom)

    def calls(self):
        with open(self.log) as handle:
            return [json.loads(line)["args"] for line in handle]

    def test_finished_steps_in_step_order(self):
        want = (self.block("S/3", "echo a\n") + "a\n[S/3] ok (2s)\n"
                + self.block("S/3_1", "text = text\n") + "b\n[S/3_1] failed (exit 1)\n"
                + self.block("S/4", "echo c\n") + "c\n[S/4] ok (1s)\n")
        self.assertEqual(self.replay(self.cli(STEPS, TEXTS)), (3, want, ""))
        self.assertNotIn(["--show", "S/5", "--script"], self.calls())

    def test_fix_step_script_uses_python_view(self):
        with mock.patch.object(replay, "print_script") as view:
            self.replay(self.cli(STEPS, TEXTS))
        self.assertEqual([(c.args[1], c.kwargs["python"]) for c in view.call_args_list],
                         [("S/3", False), ("S/3_1", True), ("S/4", False)])

    def test_new_session_prints_nothing(self):
        self.assertEqual(self.replay(self.cli()), (0, "", ""))
        self.assertEqual(self.calls(), [["--show", "S", "--json"]])

    def test_missing_artifacts_and_empty_output_do_not_abort(self):
        steps = [{"step": "1", "outcome": "ok", "status": "ok"},
                 {"step": "2", "outcome": "not-run", "status": "not-run"},
                 {"step": "3", "outcome": "ok"}]
        texts = {"S/2/script": "echo b\n", "S/2/out": "",
                 "S/3/script": "echo c\n", "S/3/out": "c\n"}
        want = ("[S/1] script not available: run failed: run: block S/1 not found\n"
                "[S/1] output not available: run failed: run: block S/1 not found\n"
                "[S/1] ok\n"
                + self.block("S/2", "echo b\n") + "[S/2] not-run\n"
                + self.block("S/3", "echo c\n") + "c\n[S/3] ok\n")
        self.assertEqual(self.replay(self.cli(steps, texts)), (3, want, ""))

    def test_unreadable_step_list_warns_only(self):
        count, out, err = self.replay(self.cli(STEPS, TEXTS, FAKE_RUN_MISSING="S"))
        self.assertEqual((count, out), (0, ""))
        self.assertEqual(err, "run-pi: warning: cannot replay the session log: "
                              "run failed: run: no such session\n")

    def test_pending_step_is_the_last_proposed_step(self):
        cases = [([], None), ([None, {"step": ""}], None),
                 (STEPS, STEPS[3]),
                 ([{"step": "2_1", "outcome": "proposed"}, {"step": "2", "outcome": "ok"}],
                  {"step": "2_1", "outcome": "proposed"}),
                 ([{"step": "1", "outcome": "proposed"}, {"step": "2", "outcome": "ok"}],
                  None),
                 ([{"step": "3", "outcome": "ok"}], None)]
        for steps, want in cases:
            with self.subTest(steps=steps):
                self.assertEqual(replay.pending_step(steps), want)

    def test_finished_steps_filter_and_order(self):
        entries = [None, {"step": ""}, {"step": 3}, {"step": "x", "outcome": "ok"},
                   {"step": "10"}, {"step": "2_10"}, {"step": "2_2"}, {"step": "2"},
                   {"step": "1", "outcome": "proposed"}]
        self.assertEqual([e["step"] for e in replay.finished_steps(entries)],
                         ["2", "2_2", "2_10", "10", "x"])


if __name__ == "__main__":
    unittest.main()
