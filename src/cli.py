"""Command-line parsing and entry point."""
import argparse
import json
import os
import sys
import textwrap

from ctl import ctl_main  # build: local
from config import DEFAULT_LABEL, HELP_FILE_MAX_BYTES, LABEL_MAX_CHARS  # build: local
from config import MENU_ITEMS, ConfigError, load_settings, settings_report  # build: local
from config import read_help_file  # build: local
from launcher import LauncherError, launch, serve_pane, start_only  # build: local
from selfmgmt import self_main  # build: local
from runcli import RunCancelled, RunError  # build: local
from tmuxctl import TmuxError  # build: local

VERSION = "0.0.0-dev"  # build: version
PROG = "run-pi"
COL = 36
WIDTH = 100

_USAGE = [
    "{prog} [-s SESSION] [options] [-- CMD...] | {prog} --start-only [options]",
    "<bundle> | {prog} [options] [-- CMD...]",
    "{prog} config [options] | {prog} ctl -s SESSION <command>",
    "{prog} --update [--check|--force] | --uninstall [--purge]",
]

_COMMANDS = [
    ("config [options]", "Print the config file path, then every config key with its "
     "value and source (flag, config or default); takes the setting flags of a launch "
     "(-m, -t, -e, --auto-*, --focus, --layout, --shell, --menu-items, --label)."),
    ("ctl -s S hold", "Hold the next step; a second call before the pause cancels it "
     "(host only; also the hold key)."),
    ("ctl -s S goto", "Select the window that needs attention: confirm first, then reply; "
     "nothing happens when none waits (goto key)."),
    ("ctl -s S interrupt", "Send SIGINT to the run process of the running step "
     "(interrupt key, after a confirmation); prints 'no running step' and sends nothing "
     "when none runs. Needs run 0.79.0 or newer to stop the step. On systems without /proc "
     "(such as macOS) it sends nothing and exits 2; Ctrl+C in the run pane stops the step "
     "there."),
    ("ctl -s S sticky [on|off]", "Hold every step on/off; no argument toggles."),
    ("ctl -s S set NAME [on|off]", "Switch auto_start, auto_end, auto_reopen, focus or "
     "lock for this session only; no argument toggles (auto_end uses auto_end_bytes, or "
     "20000 (<20KB) when it is 0; lock icon follows the active window or pane)."),
    ("ctl -s S menu", "Open the session menu with live state (menu key); takes the key flags, "
     "--help-file, --menu-items, --shell, the --auto-* flags and --focus."),
    ("ctl -s S help", "Print the key help (menu Help entry; takes the key flags and --help-file; "
     "a leading --popup shows it in the popup viewer)."),
    ("ctl -s S config", "Print the settings like 'config'; a value changed from the "
     "menu shows the source session (menu Settings entry; takes --KEY VALUE flags; "
     "a leading --popup shows it in the popup viewer)."),
    ("--update [--check|--force]", "Replace this executable with the latest release. "
     "--check only reports (exit 10 when an update exists); --force reinstalls."),
    ("--uninstall [--purge]", "Remove this executable; --purge also deletes the state "
     "directory and the config file."),
]

_OPTIONS = [
    ("-s, --session SESSION", "Bind an existing run-block session (active, completed, or "
     "archived). Without it, a bundle on stdin starts a new session, and a terminal "
     "on stdin starts a rule-only session."),
    ("--start-only", "Start a new session as a launch without -s would, print one JSON "
     "line on stdout (see Exit codes) and exit without opening tmux; then launch with "
     "-s SESSION. Takes the setting flags and the config file; not with -s, -n, "
     "-- CMD..., --update or --uninstall (exit 2). The stdout of run goes to stderr."),
    ("-p, --prompt TEXT", "Text passed to 'run --start' as --prompt; run embeds it in "
     "the started session bundle (===== Prompt =====). Repeatable, passed in order, "
     "must not be empty; only where a session is started (a launch without -s, "
     "--start-only), with -s exit 2. No config key."),
    ("-m, --model MODEL", "Model name (config: model)."),
    ("-t, --thinking LEVEL", "Thinking level: off, minimal, low, medium, high, xhigh "
     "(config: thinking)."),
    ("-e, --extension PATH", "Extra pi extension; repeatable. Replaces config "
     "'extensions'."),
    ("--auto-start off|clean", "Skip Enter on START STEP without findings "
     "(config: auto_start; default off)."),
    ("--auto-allow CATS", "Comma-separated finding categories confirmed automatically "
     "(config: auto_allow)."),
    ("--auto-end-bytes N", "Auto-confirm END STEP up to N bytes "
     "(config: auto_end_bytes; default 0)."),
    ("--auto-reopen on|off", "Reopen a completed or archived bound session without asking "
     "(config: auto_reopen; default on)."),
    ("--auto-max-steps N", "After N auto-confirmed steps in a row, hold every step until "
     "'ctl sticky off' (config: auto_max_steps; default 0 = no limit)."),
    ("--focus manual|auto", "manual never switches the visible window or pane; auto keeps the "
     "active side in front, leaving copy mode there: run while a card waits or a step runs and "
     "the agent once the call returns or the model waits for a reply, where agent and run "
     "share one place (tabs, a zoomed split window, an open shell); with both split panes "
     "shown run only for a waiting card and the agent again once it is confirmed; never away "
     "from a shell in full view (config: focus; default auto in both layouts; the menu "
     "switches it per session)."),
    ("--layout tabs|split|auto", "tabs: agent and run windows as tabs; split: one window "
     "with the agent pane left (split_ratio percent, default 50) and the run pane right; "
     "auto: split when the terminal has at least split_min_cols columns (default 160) at "
     "launch, else tabs (config: layout; default auto)."),
    ("--shell on|off", "on adds the shell: the operator login shell on the host, started "
     "in the session workdir without the RUN_PI_* contract; it is not part of the session "
     "steps (config: shell; default on). Its tab stays hidden until shell_key opens the "
     "shell with the focus; the same key hides it again, giving the focus to run while a "
     "card waits or a step runs and to the agent otherwise, and the process keeps running. "
     "When the shell exits, it is hidden the same way and the next shell_key starts a new "
     "shell in the session workdir."),
    ("--menu-items LIST", "Comma list of menu entries to show: %s "
     "(config: menu_items; default all)." % ", ".join(MENU_ITEMS)),
    ("--label TEXT", "Name shown instead of %s in the status line (followed by "
     "-SESSION), the menu title, the quit prompt and the agent window exit message; "
     "shown literally, 1-%d characters without control characters or line breaks "
     "(config: label; default %s)." % (DEFAULT_LABEL, LABEL_MAX_CHARS, DEFAULT_LABEL)),
    ("--help-file PATH", "Text or Markdown file shown in the help popup and 'ctl help' "
     "after the built-in key help, read each time the help opens; UTF-8, at most %d "
     "bytes; a missing or invalid file fails at launch, one that vanishes later shows a "
     "one-line notice (config: help_file; default none)." % HELP_FILE_MAX_BYTES),
    ("-n, --dry-run", "Print the env contract, the resolved run and runner paths, "
     "the window PATH, and tmux commands; change nothing."),
    ("--check", "With --update: report only; exit 10 when a newer version exists."),
    ("--force", "With --update: reinstall even when the version is current."),
    ("--purge", "With --uninstall: also delete state and config."),
    ("-V, --version", "Print the version and exit."),
    ("-h, --help", "Print this help and exit."),
]

_ENV = [
    ("RUN_PI_CONFIG", "Config file (default ~/.config/run-pi/config); must exist "
     "when set."),
    ("RUN_PI_UPDATE_URL", "Override the download URL used by --update."),
    ("RUN_PI_STATE_DIR", "State directory (default ~/.local/state/run-pi)."),
]

# (code, meaning, what --start-only prints on stdout); README mirrors each row.
_EXIT_CODES = [
    ("0", "Success", 'one JSON line {"schema": 1, "ok": true, "session": "S"}'),
    ("1", "Runtime error", "one JSON line with ok false and error.code failed"),
    ("2", "Usage or configuration error", "no JSON; the message goes to stderr"),
    ("10", "--update --check: an update is available", "not used"),
    ("130", "Session start cancelled", "one JSON line with ok false and error.code "
     "cancelled"),
]

_NOTES = [
    "Precedence: flag > [default] section of the config file > built-in default; "
    "'run-pi config' shows which one set each value.",
    "Config keys: model, thinking, extensions, auto_start, auto_allow, "
    "auto_end_bytes, auto_reopen, auto_max_steps, large_output_bytes, card_frame, "
    "tool_result_max_bytes, menu_items, label, help_file, mouse, focus, layout, split_ratio, "
    "split_min_cols, shell, "
    "bell_confirm, bell_reply, prefix, "
    "hold_key, goto_key, help_key, menu_key, quit_key, shell_key, interrupt_key, zoom_key, "
    "lock_key, hold_chord, goto_chord, help_chord, menu_chord, quit_chord, shell_chord, "
    "interrupt_chord, zoom_chord, lock_chord.",
    "Keys inside the tmux session are pressed after the prefix (default C-b): "
    "hold_key (default p) holds the next step and shows the run window (pressed again "
    "before the pause, it cancels the request); goto_key (default "
    "g) selects the window that needs attention (confirm first, then reply); "
    "interrupt_key (default i) asks to confirm, then sends SIGINT to the running step so "
    "run stops it and shows END STEP (Ctrl+C in the run pane does the same and no longer "
    "closes the pane; on systems without /proc, such as macOS, the interrupt key, chord, "
    "menu entry and hint are hidden even when configured, and Ctrl+C there stops the "
    "step); lock_key (default l) locks the focus on the current window or pane "
    "until pressed again; help_key "
    "(default h) opens the help popup; menu_key (default m) opens a menu that shows "
    "each setting with a check mark while it is on and changes it for this session only (" + ", ".join(MENU_ITEMS) + "; the settings entry shows every "
    "setting with its source; shell and zoom show under the same conditions as their keys; "
    "an entry's letter is the prefix key of its action when that key is one character, "
    "other entries have no letter; menu_items hides entries); quit_key (default q) asks to confirm, "
    "then stops the agent and closes the session; with shell = on shell_key (default s) "
    "opens the shell (its tab shows and gets the focus) and hides it again (after the shell "
    "exits it starts a new one); "
    "in split zoom_key (default z) zooms the active pane to the whole window and back. "
    "'none' disables a key. The optional hold_chord, goto_chord, interrupt_chord, "
    "help_chord, menu_chord, "
    "quit_chord, shell_chord, zoom_chord and lock_chord bind the same actions without the prefix "
    "(default none). The status line shows the keys as Ctrl+b: pause goto interrupt lock "
    "help menu quit (zoom in split, shell with shell = on; the "
    "underlined first letter of each word is the key; a client narrower than these hints "
    "plus the left part and the live state shows only the menu key, unless the menu has "
    "no key or chord) "
    "and the effective "
    "auto-start (off|clean) and auto-end "
    "(off or a limit such as <50KB, KB = 1000 bytes) settings; "
    "its left part shows label (default run-pi) and the session, such as run-pi-S; "
    "while the prefix is held the prefix name is highlighted and the keys turn bold; "
    "the words lock, zoom, shell, help, menu and pause are highlighted (bold dark "
    "text on cyan) while the focus lock is on, the pane is zoomed, the shell, the "
    "help popup or the menu is open, or a pause is requested; "
    "HOLD appears while a hold is set, and with auto_max_steps "
    "the remaining auto-confirmed steps (or HOLD all when the limit caused it); "
    "while the agent waits it shows the time since the model last answered "
    "(m:ss, h:mm:ss from one hour).",
    "Tabs and pane titles mark a window [working] (the model works "
    "on a turn), [running] (a step executes), [confirm] "
    "(the run window waits for you: START STEP, END STEP, reopen) or [reply] (the model "
    "finished its turn), drawn in the style of the tab or title. The status line shows "
    "no state labels: only while the run window waits for a decision it shows the "
    "yellow card run: confirm left of the prefix key hint. working never rings, never "
    "takes the focus and goto never selects it. bell_confirm and bell_reply "
    "(on|off, default off) ring the "
    "tmux bell on the matching window. run reports each card phase over "
    "RUN_BLOCK_PHASE_FD, so an auto-confirmed card shows no confirm; a run without "
    "that channel shows confirm and rings after a short grace period, but leaves the "
    "focus and the scroll as they are. "
    "With focus = auto, the default in both layouts, the broker keeps the active side "
    "in front: run while a card waits or a step runs, the agent once the call returns "
    "or the model waits for a reply; it selects the pane and leaves copy mode there so "
    "the newest output shows. With both split panes shown only a waiting card selects "
    "run and its confirmation gives the focus back; a shell in full view is never "
    "switched away from, and an open shell beside them keeps the keyboard while agent "
    "and run swap in the left place; focus = manual "
    "never switches, and the menu entry focus (ctl set focus) switches it for the "
    "running session. The lock key (menu entry lock, ctl set lock) locks the focus: "
    "the broker stops switching and scrolling, and a key icon (\u26bf) marks the tab and "
    "pane title in front; it follows the active window or pane, also after a switch by "
    "hand, until the lock is turned off.",
    "In layout = split the status line draws a tab per pane (agent, run) with "
    "the same labels and look as in tabs: an expanded tab (shown in a pane) starts "
    "with a window mark and a collapsed one (hidden while the window is zoomed on the "
    "other pane) with a low bar, the "
    "tab of the active pane is styled like the active tab and the others like an "
    "inactive tab, and a click on a tab shows its pane in its place, as "
    "focus, hold and goto do (tmux 3.2+, mouse on). "
    "The pane borders show the titles agent and run with the same "
    "state labels as the tabs; the active pane title is styled like the active tab, the "
    "other like an inactive tab, and both border lines keep one color; focus, hold and "
    "goto select panes instead of windows. "
    "With shell = on a third tab shell is drawn only while the shell is open: "
    "shell_key moves the shell pane into the right place and selects it, and agent and "
    "run share the left place (their tab clicks, hold and goto switch it and select it, "
    "auto-focus only switches it; the hidden one waits in a holding window). A click on "
    "the shell tab only "
    "selects the shell pane and never hides it; shell_key hides it again, the shell "
    "process keeps running, agent and run return to their places, and the focus goes to "
    "run while a card waits or a step runs, else to the agent (with the lock off and "
    "focus = auto). "
    "The width for layout = auto is checked once at launch.",
    "mouse (on|off, default on) sets the tmux mouse option: tabs are clickable and the "
    "wheel scrolls tmux history. With the mouse on, terminal text selection needs "
    "Shift+drag; when xclip is installed, a drag in copy mode copies to the clipboard.",
    "run-pi enables tmux extended keys on its private server, so Shift+Enter inserts "
    "a new line and Enter submits; if the terminal cannot report modifiers, use Ctrl+J.",
    "Without -s, run-pi starts the session through 'run --start': from a bundle on "
    "stdin, or rule-only when stdin is a terminal; [S] DONE closes "
    "it and a completed session is packed with 'run --clean' on exit. One run-pi "
    "per session at a time.",
    "With '-- CMD...' run-pi exports the RUN_PI_* env contract and runs CMD "
    "instead of pi.",
    "Internal: '--serve-pane FILE' runs the broker in the tmux run window; "
    "run-pi starts it itself.",
]


def _rows(rows):
    out = []
    for left, desc in rows:
        lines = textwrap.wrap(desc, WIDTH - COL) or [""]
        if len(left) + 2 < COL:
            out.append(("  " + left).ljust(COL) + lines[0])
        else:
            out.append("  " + left)
            out.append(" " * COL + lines[0])
        out.extend(" " * COL + line for line in lines[1:])
    return out


def help_text():
    lines = ["Usage:"]
    lines += ["  " + u.format(prog=PROG) for u in _USAGE]
    lines += ["", "Commands:"] + _rows(_COMMANDS)
    lines += ["", "Options:"] + _rows(_OPTIONS)
    lines += ["", "Environment:"] + _rows(_ENV)
    lines += ["", "Exit codes:"] + _rows(
        (code, "%s; --start-only: %s." % (meaning, json_out))
        for code, meaning, json_out in _EXIT_CODES) + [""]
    for note in _NOTES:
        lines += textwrap.wrap(note, 80) + [""]
    return "\n".join(lines).rstrip("\n") + "\n"


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ConfigError(message)


def _build_parser():
    p = _Parser(prog=PROG, add_help=False)
    p.add_argument("-s", "--session")
    p.add_argument("-p", "--prompt", action="append")
    p.add_argument("-m", "--model")
    p.add_argument("-t", "--thinking")
    p.add_argument("-e", "--extension", action="append")
    p.add_argument("--auto-start")
    p.add_argument("--auto-allow")
    p.add_argument("--auto-end-bytes")
    p.add_argument("--auto-reopen")
    p.add_argument("--auto-max-steps")
    p.add_argument("--menu-items")
    p.add_argument("--focus")
    p.add_argument("--layout")
    p.add_argument("--shell")
    p.add_argument("--label")
    p.add_argument("--help-file")
    p.add_argument("-n", "--dry-run", action="store_true")
    p.add_argument("--start-only", action="store_true")
    p.add_argument("--update", action="store_true")
    p.add_argument("--uninstall", action="store_true")
    p.add_argument("--check", action="store_true")
    p.add_argument("--force", action="store_true")
    p.add_argument("--purge", action="store_true")
    p.add_argument("-V", "--version", action="store_true")
    p.add_argument("-h", "--help", action="store_true")
    return p


def parse_args(argv):
    """Return (namespace, cmd); cmd is None without '--'."""
    cmd = None
    if "--" in argv:
        i = argv.index("--")
        argv, cmd = argv[:i], argv[i + 1:]
        if not cmd:
            raise ConfigError("'--' requires a command")
    ns, extra = _build_parser().parse_known_args(argv)
    if extra:
        raise ConfigError("unexpected argument: %s" % extra[0])
    if ns.session is not None and not ns.session.strip():
        raise ConfigError("--session must not be empty")
    _check_prompts(ns)
    _check_start_only(ns, cmd)
    _check_self_flags(ns, cmd)
    return ns, cmd


def _check_prompts(ns):
    """`-p` texts go only to a session start (docs/adr/0004-start-only.md)."""
    if not ns.prompt:
        return
    if any(not text.strip() for text in ns.prompt):
        raise ConfigError("--prompt must not be empty")
    if ns.session is not None:
        raise ConfigError("--prompt cannot be combined with -s/--session")


def _check_start_only(ns, cmd):
    if not ns.start_only:
        return
    for flag, used in (("-s/--session", ns.session is not None),
                       ("-n/--dry-run", ns.dry_run), ("-- CMD...", cmd is not None),
                       ("--update", ns.update), ("--uninstall", ns.uninstall)):
        if used:
            raise ConfigError("--start-only cannot be combined with %s" % flag)


def _check_self_flags(ns, cmd):
    if ns.update and ns.uninstall:
        raise ConfigError("--update and --uninstall are mutually exclusive")
    if (ns.check or ns.force) and not ns.update:
        raise ConfigError("--check and --force require --update")
    if ns.check and ns.force:
        raise ConfigError("--check and --force are mutually exclusive")
    if ns.purge and not ns.uninstall:
        raise ConfigError("--purge requires --uninstall")
    if ns.update or ns.uninstall:
        allowed = {"update", "uninstall", "check", "force", "purge", "help", "version"}
        extras = [k for k, v in vars(ns).items() if v and k not in allowed]
        if extras or cmd is not None:
            raise ConfigError("--update and --uninstall take no other options")


def flag_values(ns):
    """Map parsed flags to raw config-key strings (None when absent)."""
    return {
        "model": ns.model,
        "thinking": ns.thinking,
        "extensions": "\n".join(ns.extension) if ns.extension else None,
        "auto_start": ns.auto_start,
        "auto_allow": ns.auto_allow,
        "auto_end_bytes": ns.auto_end_bytes,
        "auto_reopen": ns.auto_reopen,
        "auto_max_steps": ns.auto_max_steps,
        "menu_items": ns.menu_items,
        "focus": ns.focus,
        "layout": ns.layout,
        "shell": ns.shell,
        "label": ns.label,
        "help_file": ns.help_file,
    }


# Parsed options that are not settings; `run-pi config` rejects them.
_NOT_SETTINGS = ("session", "prompt", "start_only", "dry_run", "update", "uninstall", "check",
                 "force", "purge", "version")


def _print_config(argv, env):
    """`run-pi config [options]`: the effective settings and their sources."""
    try:
        ns, cmd = parse_args(argv)
        if ns.help:
            sys.stdout.write(help_text())
            return 0
        if cmd is not None or any(getattr(ns, k) for k in _NOT_SETTINGS):
            raise ConfigError("config takes only setting flags")
        sys.stdout.write(settings_report(load_settings(env, flag_values(ns))))
    except ConfigError as exc:
        print("%s: error: %s" % (PROG, exc), file=sys.stderr)
        return 2
    return 0


def _read_bundle(stdin):
    """The bundle piped on stdin, or None when stdin is a terminal (rule-only start)."""
    if stdin.isatty():
        return None
    bundle = stdin.read()
    if not bundle.strip():
        raise LauncherError("empty bundle on stdin")
    return bundle


def _print_result(fields):
    """Print the one --start-only JSON line (docs/adr/0004-start-only.md)."""
    print(json.dumps(dict({"schema": 1}, **fields)), flush=True)


def _start_failed(ns, code, kind, exc):
    """Exit `code`; with --start-only print the error result first."""
    if ns.start_only:
        fields = {"ok": False}
        if getattr(exc, "session", None):
            fields["session"] = exc.session
        fields["error"] = {"code": kind, "message": str(exc)}
        _print_result(fields)
    return code


def main(argv=None, env=None, stdin=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    env = dict(os.environ if env is None else env)
    stdin = sys.stdin if stdin is None else stdin
    if argv[:1] == ["ctl"]:
        return ctl_main(argv[1:], env)
    if argv[:1] == ["config"]:
        return _print_config(argv[1:], env)
    if argv[:1] == ["--serve-pane"]:
        if len(argv) != 2:
            print("%s: error: --serve-pane takes one file" % PROG, file=sys.stderr)
            return 2
        return serve_pane(argv[1], env)
    try:
        ns, cmd = parse_args(argv)
        if ns.help:
            sys.stdout.write(help_text())
            return 0
        if ns.version:
            print("%s %s" % (PROG, VERSION))
            return 0
        if ns.update or ns.uninstall:
            return self_main(ns, env, VERSION)
        settings = load_settings(env, flag_values(ns))
        if settings["help_file"]:
            read_help_file(settings["help_file"])
    except ConfigError as exc:
        print("%s: error: %s" % (PROG, exc), file=sys.stderr)
        return 2
    try:
        bundle = None if ns.session is not None else _read_bundle(stdin)
        prompts = list(ns.prompt or ())
        if ns.start_only:
            session = start_only(settings, env, bundle, prompts=prompts)
            _print_result({"ok": True, "session": session})
            return 0
        return launch(settings, ns.session, cmd, env, dry_run=ns.dry_run, bundle=bundle,
                      prompts=prompts)
    except RunCancelled as exc:
        print("%s: session start cancelled" % PROG, file=sys.stderr)
        return _start_failed(ns, 130, "cancelled", exc)
    except (LauncherError, RunError, TmuxError) as exc:
        print("%s: error: %s" % (PROG, exc), file=sys.stderr)
        return _start_failed(ns, 1, "failed", exc)


if __name__ == "__main__":
    sys.exit(main())
