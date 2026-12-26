"""Full launch through a real tmux on a pseudo-terminal with a stub wrapper."""
import fcntl
import os
import shutil
import subprocess
import sys
import termios
import time
import unittest

from helpers import TmpDirCase, make_fake_run

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")

WRAPPER = """#!/bin/sh
echo "gateway-one: signed in" >&2
echo "gateway-two: signed in" >&2
printf 'press Enter to continue\\n' >&2
read -r _
printf '\\033[?1049h\\033[2J\\033[HFULLSCREEN-UP'
sleep 30
"""

CHILD = """
import sys
sys.path.insert(0, %r)
import launcher
from config import defaults
tmp = sys.argv[1]
settings = defaults()
settings.update(state_dir=tmp + "/state", config_path="x")
env = {"PATH": %r, "FAKE_RUN_LOG": tmp + "/run.log", "TMUX_TMPDIR": tmp, "TERM": "xterm"}
code = launcher.launch(settings, "S1", [tmp + "/wrapper"], env, run_bin=tmp + "/run",
                       serve_argv=["sh", "-c", "sleep 30", "serve"])
print("LAUNCH-CODE", code)
""" % (SRC, os.environ.get("PATH", ""))


@unittest.skipUnless(shutil.which("tmux"), "tmux not installed")
class LaunchPtyTest(TmpDirCase):
    def tmux(self, *args):
        proc = subprocess.run(["tmux", "-L", "run-pi-S1"] + list(args), capture_output=True,
                              text=True, env=dict(os.environ, TMUX_TMPDIR=self.tmp))
        return proc.stdout

    def capture(self, window):
        return self.tmux("capture-pane", "-p", "-t", "run-pi-S1:" + window)

    def wait_for(self, text, window_list=False):
        deadline = time.time() + 10
        while time.time() < deadline:
            if window_list:
                found = text in self.tmux("list-clients", "-F", "#{window_name}")
            else:
                found = text in self.capture("agent")
            if found:
                return True
            time.sleep(0.1)
        return False

    def test_wrapper_startup_lines_visible_and_prompt_answerable(self):
        make_fake_run(self.tmp)
        wrapper = os.path.join(self.tmp, "wrapper")
        with open(wrapper, "w") as handle:
            handle.write(WRAPPER)
        os.chmod(wrapper, 0o755)
        script = os.path.join(self.tmp, "child.py")
        with open(script, "w") as handle:
            handle.write(CHILD)
        master, slave = os.openpty()

        def ctty():
            os.setsid()
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

        env = dict(os.environ, TERM="xterm", TMUX_TMPDIR=self.tmp)
        env.pop("TMUX", None)
        proc = subprocess.Popen([sys.executable, script, self.tmp], stdin=subprocess.DEVNULL,
                                stdout=slave, stderr=slave, preexec_fn=ctty, env=env)
        os.close(slave)

        def cleanup():
            subprocess.run(["tmux", "-L", "run-pi-S1", "kill-server"], env=env,
                           stderr=subprocess.DEVNULL)
            proc.kill()
            proc.wait()
            os.close(master)
        self.addCleanup(cleanup)
        self.assertTrue(self.wait_for("press Enter to continue"))
        self.assertTrue(self.wait_for("agent", window_list=True))  # client attached
        shown = self.capture("agent")
        self.assertEqual(shown.count("signed in"), 2, msg=shown)
        self.assertEqual(self.tmux("display-message", "-p", "#{window_name}"), "agent\n")
        os.write(master, b"\r")
        self.assertTrue(self.wait_for("FULLSCREEN-UP"), msg=self.capture("agent"))


if __name__ == "__main__":
    unittest.main()
