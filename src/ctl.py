"""Host-side `run-pi ctl`: write approval state files in the host-only dir."""
import os
import shlex
import signal
import sys
import time

from config import ConfigError, load_settings, state_dir  # build: local
from config import DEFAULT_AUTO_END_BYTES, KEY_NAMES  # build: local
from config import SCHEMA, read_help_file, settings_doc  # build: local
from textdoc import doc_heading, doc_row, doc_text, markdown_doc, plain_text  # build: local
from tmuxctl import AUTO_MARK, Tmux, TmuxError, parse_panes, readable_key  # build: local
from tmuxctl import STATE_SEPARATOR, elapsed_text, hold_label, platform_bindings  # build: local
from launcher import Layout, LauncherError  # build: local
from runcli import hold_path, limit_path, sticky_path  # build: local
from runcli import PAUSE_OWN, PAUSE_SERVED, pause_lock, pause_path  # build: local
from runcli import LOCK_NAME, clear_lock, read_lock  # build: local
from runcli import read_auto, read_wait, touch, write_auto  # build: local
from runcli import effective_settings, write_option  # build: local
from runcli import process_start_time, read_step_pid, step_interrupt_available  # build: local
from viewer import show_popup  # build: local

COMMANDS = ("hold", "goto", "interrupt", "sticky", "set", "menu", "help", "status", "config")
SWITCHES = ("auto_start", "auto_end", "auto_reopen", "focus", "lock")
AUTO_KEYS = ("auto_start", "auto_end_bytes", "auto_reopen")
STATUS_KEYS = AUTO_KEYS + ("auto_max_steps",)
# Launch values of the switchable settings, passed by the menu to `set`.
SWITCH_KEYS = AUTO_KEYS + ("focus",)
# Settings `ctl help` takes: the keys it lists and the caller help file.
HELP_KEYS = KEY_NAMES + ("help_file",)
MENU_KEYS = HELP_KEYS + ("label", "menu_items", "shell") + SWITCH_KEYS
USAGE = ("usage: run-pi ctl -s SESSION hold | goto | interrupt | sticky [on|off|toggle] | "
         "set NAME [on|off|toggle] | menu | help [--popup] [--prefix K ...] | "
         "status | config [--popup] [--KEY VALUE ...]\n")
INTERRUPT_UNAVAILABLE = ("step interrupt is unavailable on this platform; "
                         "press Ctrl+C in the run pane")


class CtlError(Exception):
    """Bad ctl invocation or missing session state."""


def _hold_dir(env, session):
    layout = Layout({"state_dir": state_dir(env)}, session)
    if not os.path.isdir(layout.hold):
        raise CtlError("no running state for session %r" % session)
    return layout.hold


def set_hold(hold_dir, tmux):
    """Request a pause, or cancel a request still pending; return the new state.

    A request creates the one-shot hold file and the request marker the hint
    highlight follows; the broker marks it served at the start card and drops
    it once the end card waits or the step ends. A served request is kept:
    the pause applies until then. The marker records whether the request
    created the hold file, so a cancel keeps a hold that sticky or an
    earlier, served request owns. The hint is marked under `pause_lock`
    with the marker change, so it never lags behind a later transition.
    """
    with pause_lock(hold_dir):
        state = _toggle_pause(hold_dir)
        tmux.mark_pause(state)
    return state


def _toggle_pause(hold_dir):
    """Apply one `ctl hold` press to the hold state; the caller holds the lock."""
    marker = pause_path(hold_dir)
    try:
        with open(marker, encoding="ascii") as handle:
            content = handle.read()
    except FileNotFoundError:
        content = None
    if content == PAUSE_SERVED:
        return True
    if content is not None:
        own = content == PAUSE_OWN
        _unlink(marker)
        if own and not os.path.exists(sticky_path(hold_dir)):
            _unlink(hold_path(hold_dir))
        return False
    own = not os.path.exists(hold_path(hold_dir))
    open(hold_path(hold_dir), "a").close()
    with open(marker, "w", encoding="ascii") as handle:
        handle.write(PAUSE_OWN if own else "")
    return True


def _unlink(path):
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def interrupt_step(hold_dir):
    """SIGINT to the recorded `run` child of the running step; True when sent.

    Nothing is sent without `step-pid` or when the start time of that pid no
    longer matches (the step ended and the pid may be reused); the step
    processes are never signalled directly, stopping them belongs to `run`.
    """
    record = read_step_pid(hold_dir)
    if record is None or process_start_time(record[0]) != record[1]:
        return False
    try:
        os.kill(record[0], signal.SIGINT)
    except ProcessLookupError:
        return False
    return True


def set_sticky(hold_dir, mode):
    """Switch sticky hold (every step) on, off, or toggle; return the new state."""
    path = sticky_path(hold_dir)
    on = (not os.path.exists(path)) if mode == "toggle" else mode == "on"
    if on:
        touch(path)
    elif os.path.exists(path):
        os.unlink(path)
    if not on:
        _release_limit(hold_dir)
    return on


def _release_limit(hold_dir):
    """Sticky off: drop the limit marker and restart the auto-confirm count."""
    if os.path.exists(limit_path(hold_dir)):
        os.unlink(limit_path(hold_dir))
    auto = read_auto(hold_dir)
    if auto:
        write_auto(hold_dir, 0, auto[1])


def switch_state(hold_dir, settings):
    """Live on/off state of every switchable menu entry."""
    eff = effective_settings(settings, hold_dir)
    return {"hold": os.path.exists(hold_path(hold_dir)),
            "hold_all": os.path.exists(sticky_path(hold_dir)),
            "auto_start": eff["auto_start"] != "off",
            "auto_end": eff["auto_end_bytes"] > 0,
            "auto_reopen": eff["auto_reopen"] == "on",
            "focus": eff["focus"] == "auto",
            "lock": read_lock(hold_dir) is not None}


def set_switch(hold_dir, settings, name, mode):
    """Switch a menu setting on/off for this session only; return the new state."""
    current = switch_state(hold_dir, settings)[name]
    on = (not current) if mode == "toggle" else mode == "on"
    if name == "auto_start":
        write_option(hold_dir, "auto_start", "clean" if on else "off")
    elif name == "auto_end":
        limit = settings["auto_end_bytes"] or DEFAULT_AUTO_END_BYTES
        write_option(hold_dir, "auto_end_bytes", limit if on else 0)
    elif name == "focus":
        write_option(hold_dir, "focus", "auto" if on else "manual")
    else:
        write_option(hold_dir, "auto_reopen", "on" if on else "off")
    return on


def set_lock(hold_dir, tmux, mode):
    """Lock the focus, or unlock it; return the new state.

    The lock icon follows the active window or pane; `on` while locked changes nothing.
    """
    current = read_lock(hold_dir)
    on = (current is None) if mode == "toggle" else mode == "on"
    if on and current is None:
        tmux.mark_lock(True)
        write_option(hold_dir, LOCK_NAME, "on")
    elif not on and current is not None:
        clear_lock(hold_dir)
        tmux.mark_lock(False)
    return on


def show_menu(session, settings, hold_dir, tmux_bin, ctl, env, panes=None):
    """Open the tmux menu built from the live state; `menu` is highlighted while open.

    tmux returns from `display-menu` once the menu closes, so the menu option
    is set around the call (a switch reopening the menu sets it again).
    """
    tmux = Tmux(session, tmux_bin, panes)
    command = tmux.menu_command(settings, ctl, switch_state(hold_dir, settings))
    tmux.mark_menu(True)
    try:
        tmux.execute(command, env)
    finally:
        tmux.mark_menu(False)


def hold_text(hold_dir):
    """Hold state from the hold files (`hold_label`)."""
    auto = read_auto(hold_dir)
    return hold_label(os.path.exists(sticky_path(hold_dir)),
                      os.path.exists(limit_path(hold_dir)),
                      os.path.exists(hold_path(hold_dir)),
                      None if auto is None else max(auto[1] - auto[0], 0))


def wait_text(hold_dir):
    """Time since the model last answered while the agent waits, else empty."""
    since = read_wait(hold_dir)
    return "" if since is None else elapsed_text(time.time() - since)


def status_text(hold_dir):
    """Hold state, then the wait clock, joined by ` | `."""
    return STATE_SEPARATOR.join(t for t in (hold_text(hold_dir), wait_text(hold_dir)) if t)


def live_status_text(hold_dir, settings):
    """Status line text: `auto` while auto-start or auto-end is on, the hold state, the clock.

    auto-reopen only reopens sessions, so it never shows the marker; the
    detailed settings are in the launch hint and the menu.
    """
    state = switch_state(hold_dir, settings)
    auto = AUTO_MARK if state["auto_start"] or state["auto_end"] else ""
    return " ".join(t for t in (auto, status_text(hold_dir)) if t)


def ctl_help_text(settings):
    return plain_text(ctl_help_doc(settings))


HELP_DESCR = {"hold": "pause: hold the next step (again before the pause: cancel)",
              "goto": "goto: select the window that needs attention",
              "interrupt": "interrupt: confirm, then stop the running step",
              "help": "help: this screen",
              "quit": "quit: confirm, then stop the agent and close the session",
              "menu": "menu: session settings, help, quit",
              "shell": "shell: open or hide the host shell (shell = on)",
              "zoom": "zoom: zoom the active pane and back (split only)",
              "lock": "lock: keep the focus where it is until pressed again"}


def _binding_row(key, action):
    return doc_row("  %s %s" % (key, HELP_DESCR[action]), key)


def ctl_help_doc(settings):
    """Compact key help: bindings, state labels, highlights, a pointer to the docs.

    Prefix keys are always listed (`disabled` when unset); chords only when set.
    The caller `help_file` follows the built-in text, read now.
    """
    prefix = readable_key(settings["prefix"]) if settings["prefix"] else "none"
    doc = [doc_heading("Keys: press the prefix (%s), release, then the key" % prefix)]
    bindings = platform_bindings()
    for action, key_name, _ in bindings:
        key = settings[key_name]
        doc.append(_binding_row(readable_key(key) if key else "disabled", action))
    chords = [_binding_row(readable_key(settings[c]), a) for a, _, c in bindings if settings[c]]
    if chords:
        doc += [doc_text(), doc_heading("Chords (no prefix)")] + chords
    sections = (("States", ("[working] model works, [running] step runs",
                            "[confirm] run window waits (yellow card), [reply] model "
                            "waits in the chat")),
                ("Highlights", ("Bold on cyan: lock on, zoom on, shell open, help or menu "
                                "open, pause requested",)),
                ("More", ("Settings, layouts and tabs: see README and run-pi --help",)))
    for heading, lines in sections:
        doc += [doc_text(), doc_heading(heading)] + [doc_text(line) for line in lines]
    if settings["help_file"]:
        doc += help_file_doc(settings["help_file"])
    return doc


def help_file_doc(path):
    """The caller help file after a blank line, or a one-line notice when unusable."""
    try:
        return [doc_text()] + markdown_doc(read_help_file(path))
    except ConfigError as exc:
        return [doc_text(), doc_text(str(exc))]


def _flags(rest, keys, extra=()):
    """Parse `--<name> VALUE` pairs (e.g. --hold-key) for config keys and extras."""
    names = {"--%s" % k.replace("_", "-"): k for k in tuple(keys) + tuple(extra)}
    if len(rest) % 2 or any(a not in names for a in rest[::2]):
        raise CtlError("accepted flags: %s (each takes a value)" % ", ".join(sorted(names)))
    return {names[f]: v for f, v in zip(rest[::2], rest[1::2])}


def _panes(flags):
    """Pane ids from `--panes AGENT,RUN` (split layout), else None (tabs)."""
    return parse_panes(flags["panes"]) if "panes" in flags else None


def _set_command(session, rest, env, out):
    if not rest or rest[0] not in SWITCHES:
        raise CtlError("set expects one of: %s" % ", ".join(SWITCHES))
    explicit = len(rest) > 1 and not rest[1].startswith("--")
    mode = rest[1] if explicit else "toggle"
    if mode not in ("on", "off", "toggle"):
        raise CtlError("set expects on, off, or toggle")
    name, rest = rest[0], rest[2 if explicit else 1:]
    if name == "lock":
        flags = _flags(rest, (), ("tmux", "panes"))
        tmux = Tmux(session, flags.get("tmux", "tmux"), _panes(flags))
        on = set_lock(_hold_dir(env, session), tmux, mode)
    else:
        extra = ("tmux", "panes") if name == "focus" else ()
        flags = _flags(rest, SWITCH_KEYS, extra)
        bound = {k: flags.pop(k) for k in extra if k in flags}
        settings = load_settings(env, flags)
        on = set_switch(_hold_dir(env, session), settings, name, mode)
        if name == "focus":
            Tmux(session, bound.get("tmux", "tmux"), _panes(bound)).mark_manual(not on)
    out.write("%s %s\n" % (name.replace("_", "-"), "on" if on else "off"))


def _status_command(session, rest, env, out):
    settings = load_settings(env, _flags(rest, STATUS_KEYS))
    out.write(live_status_text(_hold_dir(env, session), settings) + "\n")


def _popup_flag(rest):
    """(popup, rest): a leading `--popup` asks for the popup viewer."""
    return (True, rest[1:]) if rest[:1] == ["--popup"] else (False, rest)


def _show(doc, popup, env, out):
    if popup:
        show_popup(doc, env, out)
    else:
        out.write(plain_text(doc))


def _config_command(session, rest, env, out):
    """Settings with sources; menu changes of a running session show as `session`."""
    popup, rest = _popup_flag(rest)
    settings = load_settings(env, _flags(rest, SCHEMA))
    hold_dir = Layout({"state_dir": state_dir(env)}, session).hold
    live = effective_settings(settings, hold_dir) if os.path.isdir(hold_dir) else None
    _show(settings_doc(settings, live), popup, env, out)


def _menu_command(session, rest, env):
    flags = _flags(rest, MENU_KEYS, ("tmux", "ctl_cmd", "panes"))
    panes = _panes(flags)
    flags.pop("panes", None)
    tmux_bin, ctl_cmd = flags.pop("tmux", "tmux"), flags.pop("ctl_cmd", None)
    if not ctl_cmd:
        raise CtlError("menu requires --ctl-cmd")
    show_menu(session, load_settings(env, flags), _hold_dir(env, session), tmux_bin,
              shlex.split(ctl_cmd), env, panes)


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
            popup, rest = _popup_flag(rest)
            _show(ctl_help_doc(load_settings(env, _flags(rest, HELP_KEYS))), popup, env, out)
            return 0
        if cmd == "set":
            _set_command(session, rest, env, out)
            return 0
        if cmd == "menu":
            _menu_command(session, rest, env)
            return 0
        if cmd == "config":
            _config_command(session, rest, env, out)
            return 0
        if cmd == "status":
            _status_command(session, rest, env, out)
            return 0
        if cmd == "goto":
            flags = _flags(rest, (), ("tmux", "panes"))
            Tmux(session, flags.get("tmux", "tmux"), _panes(flags)).goto()
            return 0
        if cmd == "hold":
            flags = _flags(rest, (), ("tmux", "panes"))
            hold_dir = _hold_dir(env, session)
            tmux = Tmux(session, flags.get("tmux", "tmux"), _panes(flags))
            out.write("HOLD\n" if set_hold(hold_dir, tmux) else "HOLD canceled\n")
            return 0
        if cmd == "sticky" and len(rest) > 1 or cmd != "sticky" and rest:
            raise CtlError("unexpected argument: %s" % (rest[-1] if rest else ""))
        if cmd == "interrupt" and not step_interrupt_available():
            raise CtlError(INTERRUPT_UNAVAILABLE)
        hold_dir = _hold_dir(env, session)
        if cmd == "interrupt":
            if not interrupt_step(hold_dir):
                out.write("no running step\n")
        elif cmd == "sticky":
            mode = rest[0] if rest else "toggle"
            if mode not in ("on", "off", "toggle"):
                raise CtlError("sticky expects on, off, or toggle")
            out.write("sticky %s\n" % ("on" if set_sticky(hold_dir, mode) else "off"))
        return 0
    except (CtlError, ConfigError, LauncherError, TmuxError) as exc:
        print("run-pi: error: %s" % exc, file=sys.stderr)
        return 2
    except OSError as exc:
        print("run-pi: error: %s" % (exc.strerror or exc), file=sys.stderr)
        return 1
