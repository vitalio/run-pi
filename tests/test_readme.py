import os
import re
import unittest

from helpers import ROOT
import cli


class ReadmeParityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as handle:
            cls.readme = handle.read()

    def test_every_help_row_is_documented(self):
        for section in (cli._COMMANDS, cli._OPTIONS, cli._ENV):
            for left, _ in section:
                with self.subTest(left=left):
                    self.assertEqual(self.readme.count("| `%s` |" % left.replace("|", "\\|")), 1)

    def test_table_rows_have_consistent_columns(self):
        width = None
        for line in self.readme.split("\n"):
            if not line.startswith("|"):
                width = None
                continue
            cols = len(re.split(r"(?<!\\)\|", line.strip())) - 2
            if width is None:
                width = cols
            with self.subTest(row=line[:40]):
                self.assertEqual(cols, width)

    def test_exit_codes_match_help(self):
        for code, meaning, json_out in cli._EXIT_CODES:
            with self.subTest(code=code):
                row = "| %s | %s | %s |" % (code, meaning, json_out)
                self.assertEqual(self.readme.count(row), 1)
        section = self.readme[self.readme.index("## Exit codes"):]
        codes = [m.group(1) for m in re.finditer(r"^\| (\d+) \|", section, re.M)]
        self.assertEqual(codes, [code for code, _, _ in cli._EXIT_CODES])

    def test_config_keys_are_documented(self):
        import config
        for key in config.SCHEMA:
            with self.subTest(key=key):
                self.assertEqual(self.readme.count("| `%s` |" % key), 1)


if __name__ == "__main__":
    unittest.main()
