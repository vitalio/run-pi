import io
import os
import shlex
import stat
import unittest

import helpers
import viewer
from textdoc import doc_heading, doc_row, doc_text, plain_text

DOC = [doc_heading("Keys"), doc_row("  p pause", "p"), doc_text("Some text.")]


class TtyStream(io.StringIO):
    def isatty(self):
        return True


class PaletteTest(unittest.TestCase):
    def test_xterm256_nearest_index(self):
        for color, want in (("#000000", 16), ("#ffffff", 231), ("#808080", 244),
                            ("#8be9fd", 117), ("#282a36", 236)):
            with self.subTest(color=color):
                self.assertEqual(viewer.xterm256(color), want)

    def test_styles_come_from_the_palette(self):
        self.assertEqual(viewer.KEY_SGR, "\x1b[38;2;139;233;253m")
        self.assertEqual(viewer.HEADING_SGR, "\x1b[1;38;2;189;147;249m")


class LessArgvTest(unittest.TestCase):
    def test_pager_scrolls_and_never_exits_by_itself(self):
        argv = viewer.less_argv("less", True)
        for flag in ("-R", "-+F", "--mouse", "--use-color", "-DP255.239"):
            with self.subTest(flag=flag):
                self.assertEqual(argv.count(flag), 1)
        for flag in ("-F", "-E", "-e"):
            with self.subTest(flag=flag):
                self.assertNotIn(flag, argv)
        self.assertEqual(argv[-1], "-Ps q close | arrows, PgUp/PgDn, wheel scroll ")

    def test_hint_has_no_prompt_escapes(self):
        for char in "%?:.\\":
            with self.subTest(char=char):
                self.assertNotIn(char, viewer.VIEW_HINT)

    def test_no_color_drops_prompt_colors(self):
        argv = viewer.less_argv("less", False)
        self.assertNotIn("--use-color", argv)
        self.assertFalse([a for a in argv if a.startswith("-D")])


class ShowPopupTest(helpers.TmpDirCase):
    def stub_less(self):
        """A stub `less` in <tmp>/bin writing its args, $LESS and stdin to files."""
        bindir = os.path.join(self.tmp, "bin")
        os.mkdir(bindir)
        path = os.path.join(bindir, "less")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write('#!/bin/sh\nd=%s\nprintf "%%s\\n" "$@" > "$d/args"\n'
                         'printf "%%s" "${LESS-unset}" > "$d/env"\n'
                         'while IFS= read -r l || [ -n "$l" ]; do printf "%%s\\n" "$l"; done'
                         ' > "$d/input"\n'
                         % shlex.quote(bindir))
        os.chmod(path, stat.S_IRWXU)
        return bindir

    def read(self, bindir, name):
        with open(os.path.join(bindir, name), encoding="utf-8") as handle:
            return handle.read()

    def test_pipe_gets_plain_text(self):
        out = io.StringIO()
        viewer.show_popup(DOC, {"PATH": self.stub_less()}, out)
        self.assertEqual(out.getvalue(), plain_text(DOC))

    def test_tty_pages_styled_text_in_less(self):
        bindir = self.stub_less()
        out = TtyStream()
        viewer.show_popup(DOC, {"PATH": bindir, "LESS": "FRX"}, out)
        self.assertEqual(out.getvalue(), "")
        body = self.read(bindir, "input")
        self.assertEqual(body.count(viewer.HEADING_SGR + "Keys"), 1)
        self.assertEqual(body.count(viewer.KEY_SGR + "p"), 1)
        self.assertEqual(self.read(bindir, "env"), "unset")
        self.assertEqual(self.read(bindir, "args").count("--use-color"), 1)

    def test_no_color_keeps_layout_without_escapes(self):
        bindir = self.stub_less()
        viewer.show_popup(DOC, {"PATH": bindir, "NO_COLOR": "1"}, TtyStream())
        body = self.read(bindir, "input")
        self.assertEqual(body.count("\x1b"), 0)
        self.assertEqual(body.split(), plain_text(DOC).split())
        self.assertEqual(self.read(bindir, "args").count("--use-color"), 0)

    def test_without_less_waits_for_enter(self):
        out, stdin = TtyStream(), io.StringIO("\nrest")
        viewer.show_popup(DOC, {"PATH": self.tmp, "NO_COLOR": "1"}, out, stdin)
        self.assertTrue(out.getvalue().endswith("\n" + viewer.ENTER_PROMPT))
        self.assertEqual(out.getvalue().count("  Keys\n"), 1)
        self.assertEqual(stdin.read(), "rest")


if __name__ == "__main__":
    unittest.main()
