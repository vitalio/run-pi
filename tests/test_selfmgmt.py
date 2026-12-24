import argparse
import contextlib
import io
import os
import stat
import sys
import unittest

from helpers import ROOT, TmpDirCase, run_cli  # noqa: F401
import selfmgmt


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def script(version, repo="o/run-pi"):
    return ('#!/usr/bin/env python3\n# run-pi-repo: %s\nVERSION = "%s"\n' % (repo, version))


def opener_for(text):
    def opener(url, timeout=None):
        if text is None:
            raise OSError("offline")
        return FakeResponse(text.encode("utf-8"))
    return opener


class SelfMgmtTest(TmpDirCase):
    def setUp(self):
        super().setUp()
        patch = unittest.mock.patch.object(selfmgmt, "REPO", "o/run-pi")
        patch.start()
        self.addCleanup(patch.stop)
        self.target = os.path.join(self.tmp, "run-pi")
        with open(self.target, "w", encoding="utf-8") as handle:
            handle.write(script("1.0.0"))
        self.env = {"RUN_PI_STATE_DIR": os.path.join(self.tmp, "state"),
                    "RUN_PI_CONFIG": os.path.join(self.tmp, "cfg", "config")}

    def call(self, fn, *args, **kw):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = fn(*args, **kw)
        return code, out.getvalue()

    def read_target(self):
        with open(self.target, encoding="utf-8") as handle:
            return handle.read()

    def test_check_reports_without_writing(self):
        code, out = self.call(selfmgmt.update, self.target, "1.0.0", self.env, check=True,
                              opener=opener_for(script("1.1.0")))
        self.assertEqual(code, 10)
        self.assertIn("1.0.0 -> 1.1.0", out)
        self.assertIn("1.0.0", self.read_target())
        code, _ = self.call(selfmgmt.update, self.target, "1.0.0", self.env, check=True,
                            opener=opener_for(script("1.0.0")))
        self.assertEqual(code, 0)

    def test_update_replaces_atomically(self):
        code, _ = self.call(selfmgmt.update, self.target, "1.0.0", self.env,
                            opener=opener_for(script("1.1.0")))
        self.assertEqual(code, 0)
        self.assertIn('"1.1.0"', self.read_target())
        self.assertTrue(os.stat(self.target).st_mode & stat.S_IXUSR)
        self.assertEqual(os.listdir(self.tmp).count("run-pi"), 1)
        self.assertFalse([n for n in os.listdir(self.tmp) if n.startswith(".run-pi.")])

    def test_current_version_needs_force(self):
        same = script("1.0.0") + "# changed\n"
        self.call(selfmgmt.update, self.target, "1.0.0", self.env, opener=opener_for(same))
        self.assertNotIn("changed", self.read_target())
        self.call(selfmgmt.update, self.target, "1.0.0", self.env, force=True,
                  opener=opener_for(same))
        self.assertIn("changed", self.read_target())

    def test_invalid_downloads_are_rejected(self):
        bad = {"foreign marker": script("2.0.0", "x/y"),
               "no marker": 'VERSION = "2.0.0"\n',
               "syntax": script("2.0.0") + "def (\n",
               "offline": None}
        for name, text in bad.items():
            with self.subTest(name), self.assertRaises(selfmgmt.SelfError):
                selfmgmt.update(self.target, "1.0.0", self.env, opener=opener_for(text))
        self.assertIn('"1.0.0"', self.read_target())

    def test_foreign_binary_is_refused(self):
        with open(self.target, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\n")
        with self.assertRaises(selfmgmt.SelfError):
            selfmgmt.uninstall(self.target, self.env)
        self.assertTrue(os.path.exists(self.target))

    def test_uninstall_keeps_state_by_default(self):
        os.makedirs(self.env["RUN_PI_STATE_DIR"])
        code, out = self.call(selfmgmt.uninstall, self.target, self.env)
        self.assertEqual(code, 0)
        self.assertFalse(os.path.exists(self.target))
        self.assertTrue(os.path.isdir(self.env["RUN_PI_STATE_DIR"]))
        self.assertIn("--purge", out)

    def test_uninstall_purge_removes_state_and_config(self):
        os.makedirs(self.env["RUN_PI_STATE_DIR"])
        os.makedirs(os.path.dirname(self.env["RUN_PI_CONFIG"]))
        with open(self.env["RUN_PI_CONFIG"], "w", encoding="utf-8") as handle:
            handle.write("[default]\n")
        self.call(selfmgmt.uninstall, self.target, self.env, purge=True)
        self.assertFalse(os.path.exists(self.env["RUN_PI_STATE_DIR"]))
        self.assertFalse(os.path.exists(os.path.dirname(self.env["RUN_PI_CONFIG"])))

    def test_self_main_reports_errors(self):
        ns = argparse.Namespace(update=True, uninstall=False, check=False, force=False,
                                purge=False)
        with open(self.target, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\n")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = selfmgmt.self_main(ns, self.env, "1.0.0", target=self.target)
        self.assertEqual(code, 1)
        self.assertIn("repository marker", err.getvalue())


class SelfFlagsTest(unittest.TestCase):
    def test_invalid_combinations(self):
        for argv in (["--check"], ["--force"], ["--purge"], ["--update", "--uninstall"],
                     ["--update", "--check", "--force"], ["--update", "-m", "x"],
                     ["--uninstall", "--", "cmd"], ["--update", "--purge"]):
            with self.subTest(argv=argv):
                code, _, err = run_cli(argv)
                self.assertEqual(code, 2, msg=err)

    def test_source_checkout_is_not_updatable(self):
        argv = [os.path.join(ROOT, "src", "cli.py")]
        with unittest.mock.patch.object(sys, "argv", argv):
            code, _, err = run_cli(["--update", "--check"])
        self.assertEqual(code, 1)
        self.assertIn("repository marker", err)


import unittest.mock  # noqa: E402

if __name__ == "__main__":
    unittest.main()
