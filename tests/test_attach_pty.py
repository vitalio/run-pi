"""Real pseudo-terminal attach with a real tmux, bundle piped on stdin."""
import fcntl
import os
import select
import shutil
import subprocess
import sys
import termios
import time
import unittest

from helpers import TmpDirCase

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")

CHILD = """
import subprocess, sys
sys.path.insert(0, %r)
import launcher
mode, sock = sys.argv[1], sys.argv[2]
tmux = ["tmux", "-S", sock, "-f", "/dev/null"]
subprocess.run(tmux + ["new-session", "-d", "-s", "t", "sleep 1"], check=True)
tty = open("/dev/tty", "rb") if mode == "devtty" else launcher.open_tty()
code = subprocess.run(tmux + ["attach-session", "-t", "t"], stdin=tty).returncode
print("ATTACH-CODE", code, tty.readable(), tty.writable())
""" % SRC


@unittest.skipUnless(shutil.which("tmux"), "tmux not installed")
class AttachPtyTest(TmpDirCase):
    def run_in_pty(self, mode):
        script = os.path.join(self.tmp, "child.py")
        with open(script, "w") as handle:
            handle.write(CHILD)
        master, slave = os.openpty()

        def ctty():
            os.setsid()
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

        env = dict(os.environ, TERM="xterm", TMUX_TMPDIR=self.tmp)
        env.pop("TMUX", None)
        proc = subprocess.Popen([sys.executable, script, mode, os.path.join(self.tmp, "sock")],
                                stdin=subprocess.PIPE, stdout=slave, stderr=slave,
                                preexec_fn=ctty, env=env)
        os.close(slave)
        proc.stdin.write(b"the bundle\n")
        proc.stdin.close()
        out = b""
        deadline = time.time() + 20
        while time.time() < deadline:
            if select.select([master], [], [], 0.2)[0]:
                try:
                    chunk = os.read(master, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                out += chunk
            elif proc.poll() is not None:
                break
        os.close(master)
        proc.kill()
        proc.wait()
        subprocess.run(["tmux", "-S", os.path.join(self.tmp, "sock"), "kill-server"],
                       stderr=subprocess.DEVNULL)
        return out.decode("utf-8", "replace")

    def test_attach_with_resolved_device_succeeds(self):
        out = self.run_in_pty("resolved")
        self.assertIn("ATTACH-CODE 0 True True", out)

    def test_attach_draws_tmux_screen_on_terminal(self):
        out = self.run_in_pty("resolved")
        drawn = out.split("ATTACH-CODE")[0]
        self.assertIn("[t]", drawn)

    def test_attach_with_dev_tty_is_rejected(self):
        out = self.run_in_pty("devtty")
        self.assertIn("can't use /dev/tty", out)
        self.assertNotIn("ATTACH-CODE 0", out)


if __name__ == "__main__":
    unittest.main()
