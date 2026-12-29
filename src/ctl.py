"""Host-side `run-pi ctl`: write approval state files in the host-only dir."""
import os
import shlex
import signal
import sys
import time

from config import ConfigError, load_settings, state_dir  # build: local
from config import BINDINGS, DEFAULT_AUTO_END_BYTES, KEY_NAMES  # build: local
from config import SCHEMA, settings_doc  # build: local
from textdoc import doc_heading, doc_row, doc_text, plain_text  # build: local
from tmuxctl import AUTO_MARK, Tmux, TmuxError, parse_panes, readable_key  # build: local
from tmuxctl import elapsed_text  # build: local
from launcher import Layout, LauncherError  # build: local
from runcli import hold_path, limit_path, sticky_path  # build: local
from runcli import PAUSE_OWN, pause_path  # build: local
from runcli import LOCK_NAME, clear_lock, read_lock  # build: local
from runcli import read_auto, read_wait, touch, write_auto  # build: local
from runcli import effective_settings, write_option  # build: local
from runcli import process_start_time, read_step_pid  # build: local
from viewer import show_popup  # build: local

COMMANDS = ("hold", "goto", "interrupt", "sticky", "set", "menu", "help", "status", "config")
SWITCHES = ("auto_start", "auto_end", "auto_reopen", "focus", "lock")
AUTO_KEYS = ("auto_start", "auto_end_bytes", "auto_reopen")
STATUS_KEYS = AUTO_KEYS + ("auto_max_steps",)
# Launch values of the switchable settings, passed by the menu to `set`.
SWITCH_KEYS = AUTO_KEYS + ("focus",)
MENU_KEYS = KEY_NAMES + ("menu_items",) + SWITCH_KEYS
USAGE = ("usage: run-pi ctl -s SESSION hold | goto | interrupt | sticky [on|off|toggle] | "
         "set NAME [on|off|toggle] | menu | help [--popup] [--prefix K ...] | "
         "status | config [--popup] [--KEY VALUE ...]\n")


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
    highlight follows; the broker drops the marker once a card waits or the
    step ends. The marker records whether the request created the hold file,
    so a cancel keeps a hold that sticky or an earlier, served request owns.
    """
    marker = pause_path(hold_dir)
    try:
        with open(marker, encoding="ascii") as handle:
            own = handle.read() == PAUSE_OWN
    except FileNotFoundError:
        own = None
    if own is not None:
        _unlink(marker)
        if own and not os.path.exists(sticky_path(hold_dir)):
            _unlink(hold_path(hold_dir))
        tmux.mark_pause(False)
        return False
    own = not os.path.exists(hold_path(hold_dir))
    open(hold_path(hold_dir), "a").close()
    with open(marker, "w", encoding="ascii") as handle:
        handle.write(PAUSE_OWN if own else "")
    tmux.mark_pause(True)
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
    """Open the tmux menu built from the live state."""
    tmux = Tmux(session, tmux_bin, panes)
    tmux.execute(tmux.menu_command(settings, ctl, switch_state(hold_dir, settings)), env)


def hold_text(hold_dir):
    if os.path.exists(sticky_path(hold_dir)):
        if os.path.exists(limit_path(hold_dir)):
            return "HOLD all (auto limit reached)"
        return "HOLD all"
    text = "HOLD" if os.path.exists(hold_path(hold_dir)) else ""
    auto = read_auto(hold_dir)
    if auto:
        text = ("%s | " % text if text else "") + "auto %d left" % max(auto[1] - auto[0], 0)
    return text


def wait_text(hold_dir):
    """Time since the model last answered while the agent waits, else empty."""
    since = read_wait(hold_dir)
    return "" if since is None else elapsed_text(time.time() - since)


def status_text(hold_dir):
    """Hold state, then the wait clock, joined by ` | `."""
    return " | ".join(t for t in (hold_text(hold_dir), wait_text(hold_dir)) if t)


def live_status_text(hold_dir, settings):
    """Status line text: `auto` while auto-start or auto-end is on, the hold state, the clock.

    auto-reopen only reopens sessions, so it never shows the marker; the
    detailed settings are in the launch hint and the menu.
    """
    state = switch_state(hold_dir, settings)
    auto = AUTO_MARK if state["auto_start"] or state["auto_end"] else ""
    return " ".join(t for t in (auto, status_text(hold_dir)) if t)


def _setting_row(key, descr):
    return doc_row("  %s   %s" % (key, descr), key)


def ctl_help_text(settings):
    return plain_text(ctl_help_doc(settings))


def ctl_help_doc(settings):
    prefix = readable_key(settings["prefix"]) if settings["prefix"] else "none"
    doc = [doc_heading("run-pi key bindings (tmux, host only)"),
           doc_text("Press the prefix (%s), release, then the key:" % prefix)]
    descr = {"hold": "pause: hold the next step and switch to the run window; "
                     "pressed again before the pause, it cancels the hold",
             "goto": "goto: select the window that needs attention (confirm, then reply)",
             "interrupt": "interrupt: ask to confirm, then stop the running step "
                          "(END STEP shows its output)",
             "help": "help: this screen",
             "quit": "quit: ask to confirm, then stop the agent and close the session",
             "menu": "menu: settings with check marks (this session only), help, quit",
             "shell": "shell: open the shell (its tab shows and gets the focus) or hide "
                      "it again; the process keeps running (shell = on)",
             "zoom": "zoom: zoom the active pane (agent, run or the open shell) to "
                     "the whole window and back (split only)",
             "lock": "lock: lock the focus (a key icon \u26bf marks the active window or pane "
                     "and follows it; auto-focus stops switching) until pressed again"}
    for action, key_name, chord_name in BINDINGS:
        key = settings[key_name]
        name = readable_key(key) if key else "disabled"
        doc.append(doc_row("  %s %s" % (name, descr[action]), name))
    chords = [(readable_key(settings[c]), descr[a]) for a, _, c in BINDINGS if settings[c]]
    chords = [doc_row("  %s %s" % (name, text), name) for name, text in chords]
    if chords:
        doc += [doc_text(), doc_heading("Chords (no prefix):")] + chords
    footer = ["",
              "Pause makes run-block wait for Enter even when auto-confirm applies.",
              "Interrupt sends SIGINT to the run process of the running step (run 0.79.0 "
              "or newer stops the step); Ctrl+C in the run pane does the same and no "
              "longer closes the pane.",
              "Keys are set by config keys prefix, hold_key, goto_key, interrupt_key, "
              "help_key, menu_key, quit_key, shell_key, zoom_key, lock_key and hold_chord, "
              "goto_chord, interrupt_chord, help_chord, menu_chord, quit_chord, shell_chord, "
              "zoom_chord, lock_chord "
              "('none' disables). menu_items lists the menu entries to show.",
              "",
              "The status line lights an orange auto indicator while auto-start or "
              "auto-end is on; the menu shows the live settings.",
              "",
              doc_heading("Approval settings (config keys, printed at launch):"),
              _setting_row("auto-start: off | clean",
                           "off asks at every START STEP; clean skips "
                           "Enter when there are no findings."),
              _setting_row("auto-end: off | <50KB",
                           "END STEP is confirmed automatically "
                           "when the output is within the limit (KB = 1000 bytes, MB = 1000 KB; "
                           "other sizes in bytes, e.g. <1500B)."),
              _setting_row("auto-reopen: off | on",
                           "on reopens a completed session without asking."),
              _setting_row("auto-max: N steps",
                           "after N auto-confirmed steps in a row every step is held."),
              "Tab labels and the status line show [running], [confirm] (the run window "
              "waits for you) or [reply] (the model waits for you in the chat); "
              "config keys bell_confirm and bell_reply ring the tab.",
              "While the agent waits the status line shows the time since the model "
              "last answered (m:ss): from a step request or [reply] until the next "
              "model request.",
              "In split the status line draws a tab per pane (agent, run, and shell "
              "while it is open): "
              "an expanded tab (shown in a pane) starts with a window mark, a collapsed one "
              "(hidden while the window is zoomed on the other pane) with a low bar; the tab "
              "of the active pane is styled like the active tab, the others like an "
              "inactive tab; a "
              "click on a tab shows its pane in its place, as focus, hold and goto do.",
              "With config key shell = on a third tab shell runs the operator login "
              "shell on the host in the session workdir; it is not part of the session "
              "steps and shows no state. Its tab stays hidden until shell_key opens "
              "the shell with the focus; the same key hides it again (its process keeps "
              "running). In tabs the tab shows only while the shell window is current; in "
              "split the shell takes the right place, agent and run share the left one, "
              "focus selects the one it shows, and a click on the shell tab only selects "
              "the shell pane.",
              "Auto-focus (config key focus, menu entry, ctl set focus) shows the run "
              "window or pane while a card needs input and the agent afterwards, "
              "leaving copy mode there; "
              "default on in both layouts. The lock key (menu entry lock, ctl set lock) "
              "keeps the focus where you put it: a key icon "
              "\u26bf marks its tab and pane title, follows the active window or pane after "
              "a switch by hand, and auto-focus stops switching until the lock is turned off.",
              "While the prefix is held the prefix name is highlighted and the keys "
              "turn bold.",
              "The words lock, zoom, shell and pause are highlighted in bold dark text "
              "on cyan while the focus lock is on, the active pane is zoomed, the shell "
              "is open, or a pause is requested and has not happened yet."]
    return doc + [n if isinstance(n, tuple) else doc_text(n) for n in footer]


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
        settings = load_settings(env, _flags(rest, SWITCH_KEYS))
        on = set_switch(_hold_dir(env, session), settings, name, mode)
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
            _show(ctl_help_doc(load_settings(env, _flags(rest, KEY_NAMES))), popup, env, out)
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
