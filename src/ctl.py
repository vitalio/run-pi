"""Host-side `run-pi ctl`: write approval state files in the host-only dir."""
import os
import sys

from config import ConfigError, load_settings, state_dir  # build: local
from config import BINDINGS, KEY_NAMES  # build: local
from launcher import Layout, LauncherError  # build: local
from runcli import hold_path, sticky_path  # build: local

COMMANDS = ("hold", "sticky", "help", "status")
USAGE = "usage: run-pi ctl -s SESSION hold | sticky [on|off|toggle] | help [--prefix K ...] | status\n"


class CtlError(Exception):
    """Bad ctl invocation or missing session state."""


def _hold_dir(env, session):
    layout = Layout({"state_dir": state_dir(env)}, session)
    if not os.path.isdir(layout.hold):
        raise CtlError("no running state for session %r" % session)
    return layout.hold


def set_hold(hold_dir):
    """Hold the next step: create the one-shot hold file."""
    open(hold_path(hold_dir), "a").close()


def set_sticky(hold_dir, mode):
    """Switch sticky hold (every step) on, off, or toggle; return the new state."""
    path = sticky_path(hold_dir)
    on = (not os.path.exists(path)) if mode == "toggle" else mode == "on"
    if on:
        open(path, "a").close()
    elif os.path.exists(path):
        os.unlink(path)
    return on


def status_text(hold_dir):
    if os.path.exists(sticky_path(hold_dir)):
        return "HOLD all"
    return "HOLD" if os.path.exists(hold_path(hold_dir)) else ""


def ctl_help_text(settings):
    prefix = settings["prefix"] or "none"
    lines = ["run-pi key bindings (tmux, host only)",
             "Press the prefix (%s), release, then the key:" % prefix]
    descr = {"hold": "pause: hold the next step and switch to the run window",
             "help": "help: this screen",
             "menu": "menu: hold next step, hold all steps on/off, help"}
    for action, key_name, chord_name in BINDINGS:
        lines.append("  %s %s" % (settings[key_name] or "disabled", descr[action]))
    chords = ["  %s %s" % (settings[c], descr[a]) for a, _, c in BINDINGS if settings[c]]
    if chords:
        lines += ["", "Chords (no prefix):"] + chords
    lines += ["",
              "Pause makes run-block wait for Enter even when auto-confirm applies.",
              "Keys are set by config keys prefix, hold_key, help_key, menu_key and "
              "hold_chord, help_chord, menu_chord ('none' disables)."]
    return "\n".join(lines) + "\n"


def _key_flags(rest):
    """Parse `--<config-key> K` overrides (e.g. --hold-key) of the running session."""
    names = {"--%s" % k.replace("_", "-"): k for k in KEY_NAMES}
    if len(rest) % 2 or any(a not in names for a in rest[::2]):
        raise CtlError("help accepts only %s KEY" % ", ".join(sorted(names)))
    return {names[f]: v for f, v in zip(rest[::2], rest[1::2])}


def ctl_main(argv, env, out=None):
    """Run one ctl command; return the exit code."""
    out = out or sys.stdout
    args = list(argv)
    try:
        if args[:1] in (["-h"], ["--help"]):
            out.write(USAGE)
            return 0
        if len(args) < 3 or args[0] != "-s" or args[2] not in COMMANDS:
            raise CtlError(USAGE.strip())
        session, cmd, rest = args[1], args[2], args[3:]
        if cmd == "help":
            out.write(ctl_help_text(load_settings(env, _key_flags(rest))))
            return 0
        if cmd == "sticky" and len(rest) > 1 or cmd != "sticky" and rest:
            raise CtlError("unexpected argument: %s" % (rest[-1] if rest else ""))
        hold_dir = _hold_dir(env, session)
        if cmd == "hold":
            set_hold(hold_dir)
        elif cmd == "sticky":
            mode = rest[0] if rest else "toggle"
            if mode not in ("on", "off", "toggle"):
                raise CtlError("sticky expects on, off, or toggle")
            out.write("sticky %s\n" % ("on" if set_sticky(hold_dir, mode) else "off"))
        else:
            out.write(status_text(hold_dir) + "\n")
        return 0
    except (CtlError, ConfigError, LauncherError) as exc:
        print("run-pi: error: %s" % exc, file=sys.stderr)
        return 2
    except OSError as exc:
        print("run-pi: error: %s" % (exc.strerror or exc), file=sys.stderr)
        return 1
