"""Print a proposed step script in the run window, optionally highlighted."""
import os
import shutil
import subprocess
import sys

SCRIPT_MIN_WIDTH = 40
SCRIPT_DIM = "\x1b[2m"
SCRIPT_RESET = "\x1b[0m"
HIGHLIGHT_TIMEOUT = 10
SCRIPT_RULE = "\u2500"
HIGHLIGHT_STYLE = ("-O", "style=dracula")


def script_border(label, width):
    """Return (top, bottom) lines; bottom is a rule of the top's length."""
    top = "%s SCRIPT %s " % (SCRIPT_RULE * 3, label)
    top += SCRIPT_RULE * max(3, max(width, SCRIPT_MIN_WIDTH) - len(top))
    return top, SCRIPT_RULE * len(top)


def highlight_script(script, python, env):
    """Return the script highlighted by pygmentize (Dracula style when known), or None."""
    binary = shutil.which("pygmentize", path=env.get("PATH"))
    if not binary:
        return None
    argv = [binary, "-l", "python" if python else "bash", "-f", "terminal256"]
    # Pygments without the Dracula style exits non-zero; retry with its default.
    for extra in (HIGHLIGHT_STYLE, ()):
        try:
            proc = subprocess.run(argv + list(extra), input=script, capture_output=True,
                                  text=True, encoding="utf-8", errors="replace",
                                  env=env, timeout=HIGHLIGHT_TIMEOUT)
        except (OSError, subprocess.SubprocessError):
            return None
        if proc.returncode == 0:
            return proc.stdout
    return None


def print_script(script, label, python=False, stream=None, env=None, width=None):
    """Print the full script between border lines; never truncate or alter it.

    Highlighting needs a TTY stream, an unset NO_COLOR, and pygmentize in PATH;
    any other case (or a pygmentize failure) prints plain text.
    """
    stream = sys.stdout if stream is None else stream
    env = os.environ if env is None else env
    if width is None:
        width = shutil.get_terminal_size().columns
    top, bottom = script_border(label, width)
    body = None
    if stream.isatty() and "NO_COLOR" not in env:
        body = highlight_script(script, python, env)
    if body is not None:
        top, bottom = SCRIPT_DIM + top + SCRIPT_RESET, SCRIPT_DIM + bottom + SCRIPT_RESET
    else:
        body = script
    if not body.endswith("\n"):
        body += "\n"
    stream.write("%s\n%s%s\n" % (top, body, bottom))
    stream.flush()
