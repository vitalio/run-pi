"""Popup viewer: a text document styled with the palette and paged by `less`."""
import os
import shutil
import subprocess
import sys

from textdoc import plain_text, styled_text  # build: local
from tmuxctl import (DRACULA_CURRENT_LINE, DRACULA_CYAN,  # build: local
                     DRACULA_FOREGROUND, DRACULA_PURPLE)  # build: local

# The bottom line of the pager; no less prompt escapes (% ? : . \) inside.
VIEW_HINT = "q close | arrows, PgUp/PgDn, wheel scroll"
ENTER_PROMPT = "Press Enter to close"
SGR_RESET = "\x1b[0m"
CUBE_LEVELS = (0, 95, 135, 175, 215, 255)
DEFAULT_WIDTH = 80


def rgb(color):
    """`#rrggbb` -> (r, g, b)."""
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def sgr(color, bold=False):
    """24-bit foreground SGR sequence for `#rrggbb`, optionally bold."""
    return "\x1b[%s38;2;%d;%d;%dm" % (("1;" if bold else "",) + rgb(color))


def xterm256(color):
    """Nearest xterm 256-color index (6x6x6 cube or gray ramp) of `#rrggbb`."""
    target = rgb(color)

    def dist(c):
        return sum((a - b) ** 2 for a, b in zip(c, target))
    idx = [min(range(6), key=lambda i: abs(CUBE_LEVELS[i] - v)) for v in target]
    cube = (16 + 36 * idx[0] + 6 * idx[1] + idx[2], tuple(CUBE_LEVELS[i] for i in idx))
    step = min(range(24), key=lambda n: abs(8 + 10 * n - sum(target) / 3))
    gray = (232 + step, (8 + 10 * step,) * 3)
    return min((cube, gray), key=lambda c: dist(c[1]))[0]


HEADING_SGR = sgr(DRACULA_PURPLE, bold=True)
KEY_SGR = sgr(DRACULA_CYAN)


def less_argv(binary, color):
    """`less` reading stdin: ANSI colors, mouse wheel, no exit on a short text."""
    argv = [binary, "-R", "-+F", "-~", "--mouse"]
    if color:
        argv += ["--use-color", "-DP%d.%d" % (xterm256(DRACULA_FOREGROUND),
                                             xterm256(DRACULA_CURRENT_LINE))]
    return argv + ["-Ps %s " % VIEW_HINT]


def terminal_width(stream):
    try:
        return os.get_terminal_size(stream.fileno()).columns
    except (OSError, ValueError, AttributeError):
        return DEFAULT_WIDTH


def show_popup(doc, env, stream=None, stdin=None):
    """Show `doc` in a popup: margins, palette styles, paged by `less`.

    Without a TTY the plain text is written unchanged; NO_COLOR keeps the
    layout without colors; without `less` in PATH the text is followed by
    ENTER_PROMPT and waits for a line on `stdin`.
    """
    stream = sys.stdout if stream is None else stream
    if not stream.isatty():
        stream.write(plain_text(doc))
        return
    color = "NO_COLOR" not in env
    styles = (HEADING_SGR, KEY_SGR, SGR_RESET) if color else ()
    body = styled_text(doc, terminal_width(stream), *styles)
    binary = shutil.which("less", path=env.get("PATH"))
    if binary:
        stream.flush()
        pager_env = {k: v for k, v in env.items() if k != "LESS"}
        try:
            subprocess.run(less_argv(binary, color), input=body, text=True,
                           encoding="utf-8", env=pager_env, check=False)
            return
        except OSError:
            pass
    stream.write(body + ENTER_PROMPT)
    stream.flush()
    (sys.stdin if stdin is None else stdin).readline()
