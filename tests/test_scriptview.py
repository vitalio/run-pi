import contextlib
import io
import json
import os
import sys

import helpers
import scriptview

SCRIPT = "echo 'café'  # 日本語\nprintf '%s\\n' \"$HOME\"\n" + "x=1\n" * 200


class TtyStream(io.StringIO):
    def isatty(self):
        return True


class ScriptViewTest(helpers.TmpDirCase):
    def stub(self, code=0):
        """Install a stub pygmentize in <tmp>/bin; return the env using it."""
        bindir = os.path.join(self.tmp, "bin")
        os.makedirs(bindir, exist_ok=True)
        self.log = os.path.join(self.tmp, "pyg.log")
        path = os.path.join(bindir, "pygmentize")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("#!%s\nimport json, sys\ndata = sys.stdin.read()\n"
                         "with open(%r, 'a') as f:\n    f.write(json.dumps(sys.argv[1:]) + '\\n')\n"
                         "sys.stdout.write('<HL>' + data)\nsys.exit(%d)\n"
                         % (sys.executable, self.log, code))
        os.chmod(path, 0o755)
        return {"PATH": bindir}

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log, encoding="utf-8") as handle:
            return [json.loads(line) for line in handle]

    def show(self, env, tty=True, python=False, script=SCRIPT, label="S/3", width=60):
        stream = TtyStream() if tty else io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            scriptview.print_script(script, label, python=python, stream=stream,
                                    env=env, width=width)
        self.assertEqual(err.getvalue(), "")
        return stream.getvalue()

    def plain(self, label="S/3", width=60, script=SCRIPT):
        top, bottom = scriptview.script_border(label, width)
        return "%s\n%s%s\n" % (top, script, bottom)

    def test_highlighted_on_tty(self):
        for python, lexer in ((False, "bash"), (True, "python")):
            with self.subTest(lexer=lexer):
                out = self.show(self.stub(), python=python)
                top, bottom = scriptview.script_border("S/3", 60)
                dim, reset = scriptview.SCRIPT_DIM, scriptview.SCRIPT_RESET
                self.assertEqual(out, "%s%s%s\n<HL>%s%s%s%s\n"
                                 % (dim, top, reset, SCRIPT, dim, bottom, reset))
                self.assertEqual(self.calls()[-1], ["-l", lexer, "-f", "terminal256"])

    def test_plain_without_tty(self):
        self.assertEqual(self.show(self.stub(), tty=False), self.plain())
        self.assertEqual(self.calls(), [])

    def test_plain_with_no_color(self):
        env = dict(self.stub(), NO_COLOR="")
        self.assertEqual(self.show(env), self.plain())
        self.assertEqual(self.calls(), [])

    def test_plain_without_pygmentize(self):
        empty = os.path.join(self.tmp, "empty")
        os.mkdir(empty)
        self.assertEqual(self.show({"PATH": empty}), self.plain())

    def test_plain_when_pygmentize_fails(self):
        self.assertEqual(self.show(self.stub(code=1)), self.plain())
        self.assertEqual(len(self.calls()), 1)

    def test_missing_final_newline_is_terminated(self):
        out = self.show({"PATH": ""}, tty=False, script="echo hi")
        self.assertEqual(out, self.plain(script="echo hi\n"))

    def test_border_width(self):
        rule = "\u2500"
        cases = (("S/3", 80, 80), ("S/3", 10, 40), ("--fix S/3", 40, 40),
                 ("S/" + "9" * 60, 40, len("--- SCRIPT S/%s ---" % ("9" * 60))))
        for label, width, size in cases:
            with self.subTest(label=label, width=width):
                top, bottom = scriptview.script_border(label, width)
                head = "%s SCRIPT %s " % (rule * 3, label)
                self.assertTrue(top.startswith(head))
                self.assertEqual(top[len(head):], rule * (size - len(head)))
                self.assertEqual((len(top), bottom), (size, rule * size))
                self.assertNotIn("-", top[:3] + top[len(head):] + bottom)
