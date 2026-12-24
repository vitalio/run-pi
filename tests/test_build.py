import ast
import contextlib
import io
import os
import runpy
import tempfile
import unittest
from unittest import mock

from helpers import ROOT  # noqa: F401  (sets sys.path)
import build
import config


class BuildTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = build.build()

    def test_single_file_is_valid_python_with_shebang(self):
        ast.parse(self.text)
        self.assertTrue(self.text.startswith("#!/usr/bin/env python3\n"))

    def test_version_injected(self):
        version = build.read("VERSION").strip()
        self.assertEqual(self.text.count('VERSION = "%s"' % version), 1)
        self.assertNotIn("0.0.0-dev", self.text)

    def test_local_imports_removed(self):
        self.assertNotIn("from config import", self.text)
        self.assertNotIn(build.LOCAL_MARK, self.text)

    def test_install_script_default_url_matches_repo(self):
        url = "https://raw.githubusercontent.com/%s/main/run-pi" % build.read("REPO").strip()
        self.assertEqual(build.read("install.sh").count("default_url=%s\n" % url), 1)

    def test_bad_arguments_exit_2(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(build.main(["--bogus"]), 2)

    def test_check_passes_on_fresh_build(self):
        self.assertEqual(build.read("run-pi"), self.text)

    def run_check(self, content, argv=("--check",)):
        """Run build.main in-process against a temp ROOT holding run-pi."""
        with tempfile.TemporaryDirectory() as tmp:
            if content is not None:
                with open(os.path.join(tmp, "run-pi"), "w", encoding="utf-8") as handle:
                    handle.write(content)
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(build, "ROOT", tmp), \
                    mock.patch.object(build, "build", return_value=self.text), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = build.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_check_main_exit_codes(self):
        code, out, _ = self.run_check(self.text)
        self.assertEqual(code, 0)
        self.assertIn("up to date", out)
        code, _, err = self.run_check(self.text + "# stale\n")
        self.assertEqual(code, 1)
        self.assertIn("out of date", err)
        code, _, err = self.run_check(None)
        self.assertEqual(code, 1)
        self.assertIn("cannot read run-pi", err)

    def test_help_exits_zero_without_building(self):
        for flag in ("--help", "-h"):
            with self.subTest(flag=flag):
                code, out, err = self.run_check(None, (flag,))
                self.assertEqual(code, 0)
                self.assertEqual(out, "")
                self.assertIn("--check", err)

    def test_duplicate_top_level_name_fails(self):
        sources = [("a", "X = 1\nimport os\n"), ("b", "import os\ndef f(): pass\n"),
                   ("c", "def X(): pass\n")]
        with self.assertRaises(SystemExit) as ctx:
            build.check_collisions(sources)
        self.assertIn("'X'", str(ctx.exception))
        build.check_collisions(sources[:2])

    def test_built_and_source_validate_categories_identically(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "run-pi")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(self.text)
            built = runpy.run_path(path, run_name="built_run_pi")
        impls = (config._categories, built["_categories"])

        def outcome(func, raw):
            try:
                return ("ok", func("k", raw))
            except Exception as exc:  # built has its own ConfigError class
                return (type(exc).__name__, str(exc))

        for raw in ("git,tests-1", "Bad", "a.b", "_x", "-x", "ok, ok2"):
            with self.subTest(raw=raw):
                self.assertEqual(outcome(impls[0], raw), outcome(impls[1], raw))


if __name__ == "__main__":
    unittest.main()
