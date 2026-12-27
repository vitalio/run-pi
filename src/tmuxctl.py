"""tmux session control: a private server per session with `pi` and `run` windows."""
import re
import shlex
import subprocess

from config import BINDINGS, DEFAULT_AUTO_END_BYTES, KEY_NAMES  # build: local

WINDOW_PI = "agent"
WINDOW_RUN = "run"
CSI_U_VERSION = (3, 5)
HISTORY_LIMIT = "50000"
COPY_TABLES = ("copy-mode", "copy-mode-vi")
CLIPBOARD_COPY = "xclip -selection clipboard -in"


def _chain(commands, quoted=False, bound=False):
    """Join tmux commands: argv with separators, or one command string.

    A bare ';' argument ends the tmux command on the command line. Commands
    stored by `bind-key` need the escaped `\\;` so the whole list is bound
    instead of the tail running immediately.
    """
    if quoted:
        return " ; ".join(shlex.join(c) for c in commands)
    sep = "\\;" if bound else ";"
    out = []
    for c in commands:
        out += ([sep] if out else []) + list(c)
    return out


def _shortcut(key, fallback):
    """display-menu shortcut: a single character, else the fallback."""
    return key if key and len(key) == 1 else fallback


# Status bar look: bar, inactive tabs and the active tab differ pairwise.
# While the tmux prefix is held the whole bar switches to the PREFIX colors.
STATUS_STYLE = "fg=colour250,bg=colour234"
TAB_STYLE = "fg=colour243,bg=colour238"
CURRENT_TAB_STYLE = "fg=colour231,bg=colour27,bold"
PREFIX_STATUS_STYLE = "fg=colour16 bg=colour208"
PREFIX_TAB_STYLE = "fg=colour16 bg=colour208"
PREFIX_CURRENT_TAB_STYLE = "fg=colour16 bg=colour220 bold"
PREFIX_LABEL = "PREFIX"
MODIFIERS = {"C": "Ctrl", "M": "Alt", "S": "Shift"}


CHECK_MARK = "\u2713 "
NO_MARK = "  "
# Menu entry -> (label, one-line explanation); the menu shows both in one row.
MENU_TEXT = {
    "hold": ("Hold next step", "pause before the next step runs"),
    "hold_all": ("Hold every step", "pause before each step until turned off"),
    "auto_start": ("Auto-start", "skip Enter on a START STEP without findings"),
    "auto_end": ("Auto-end", "confirm END STEP when the output is up to %d bytes"),
    "auto_reopen": ("Auto-reopen", "reopen a completed session without asking"),
    "help": ("Help", "key bindings and settings"),
    "quit": ("Quit", "stop the agent and close the session"),
}
MENU_SHORTCUTS = {"hold_all": "o", "auto_start": "s", "auto_end": "e",
                  "auto_reopen": "r", "quit": "q"}
AUTO_FLAGS = (("--auto-start", "auto_start"), ("--auto-end-bytes", "auto_end_bytes"),
              ("--auto-reopen", "auto_reopen"))


def prefix_conditional(normal, held):
    """A style format that picks `held` while the prefix is pressed.

    Branches use spaces between attributes, because a comma would end a branch.
    """
    return "#{?client_prefix,%s,%s}" % (held, normal.replace(",", " "))


class TmuxError(Exception):
    """A tmux call failed; the message is short and safe to print."""


ACTION_LABELS = {"hold": "pause", "help": "help", "menu": "menu", "quit": "quit"}
TMUX_KEY_MARK = "#[reverse]%s#[noreverse]"


def readable_key(name):
    """tmux key name in words: `C-b` -> `Ctrl+b`, `M-S-F5` -> `Alt+Shift+F5`."""
    mods = []
    while len(name) > 2 and name[0] in MODIFIERS and name[1] == "-":
        mods.append(MODIFIERS[name[0]])
        name = name[2:]
    return "+".join(mods + [name])


def _hint(key, action, mark):
    """`p(ause)` when the key starts the label, else `Alt+x:pause`."""
    label = ACTION_LABELS[action]
    if len(key) == 1 and label.startswith(key):
        return "%s(%s)" % (mark % key, label[1:])
    return "%s:%s" % (mark % readable_key(key), label)


def key_hint(settings, mark="%s"):
    """Effective keys, e.g. `Ctrl+b, then p(ause) h(elp) m(enu) q(uit)`.

    `mark` is a format applied to each key (the key letter is highlighted
    individually in the status line); chords follow, separated by `|`.
    """
    prefixed = [_hint(settings[k], a, mark) for a, k, _ in BINDINGS if settings[k]]
    chords = [_hint(settings[c], a, mark) for a, _, c in BINDINGS if settings[c]]
    parts = []
    if prefixed:
        head = "%s, then " % readable_key(settings["prefix"]) if settings["prefix"] else ""
        parts.append(head + " ".join(prefixed))
    parts += chords
    return " | ".join(parts)


def state_text(settings):
    """Approval settings in words, e.g. `auto-start: off | auto-end: up to 20000 bytes`."""
    end = settings["auto_end_bytes"]
    parts = ["auto-start: %s" % settings["auto_start"],
             "auto-end: %s" % ("up to %d bytes" % end if end else "off"),
             "auto-reopen: %s" % settings["auto_reopen"]]
    if settings["auto_max_steps"]:
        parts.append("auto-max: %d steps" % settings["auto_max_steps"])
    return " | ".join(parts)


def hint_line(settings):
    """Plain-text key hints and approval settings (printed at launch)."""
    keys = key_hint(settings)
    return "%s | %s" % (keys, state_text(settings)) if keys else state_text(settings)


def status_format(settings, status_cmd):
    """status-right text; each key letter is highlighted on its own."""
    keys = key_hint(settings, TMUX_KEY_MARK)
    text = "%s | %s" % (keys, state_text(settings)) if keys else state_text(settings)
    return "%s #(%s)" % (text, status_cmd)


def key_flags(settings):
    """`--<key> VALUE` flags carrying the effective key settings to `ctl`."""
    flags = []
    for name in KEY_NAMES:
        flags += ["--%s" % name.replace("_", "-"), settings[name] or "none"]
    return flags


def auto_flags(settings):
    """Launch values of the approval settings the menu can switch for the session."""
    return [x for flag, key in AUTO_FLAGS for x in (flag, str(settings[key]))]


def quit_command(tmux):
    return ["confirm-before", "-p", "Quit run-pi and stop the agent? (y/n)",
            shlex.join(["kill-session", "-t", tmux.name])]


class Tmux:
    def __init__(self, session, binary="tmux"):
        self.binary = binary
        self.name = "run-pi-" + session

    def argv(self, *args):
        return [self.binary, "-L", self.name] + list(args)

    def pane_shell(self, runner):
        """Shell text for window 0: run the command, report failure, end the session."""
        kill = shlex.join(self.argv("kill-session", "-t", self.name))
        return ("%s; rc=$?; if [ $rc -ne 0 ]; then printf 'run-pi: exited with "
                "status %%s; press Enter\\n' $rc; read -r _; fi; %s"
                % (shlex.join(runner), kill))

    def start_commands(self, runner, serve, cwd):
        """Return the tmux argv lists that create both windows (agent window selected).

        The run window is created detached and the agent window is selected
        explicitly, so focus starts on the agent output.
        """
        # history-limit must be set before the first pane exists, so it shares
        # one tmux invocation with new-session (start-server keeps it alive).
        first = _chain([
            ["start-server"],
            ["set-option", "-g", "history-limit", HISTORY_LIMIT],
            ["new-session", "-d", "-s", self.name, "-n", WINDOW_PI, "-c", cwd,
             self.pane_shell(runner)],
        ])
        return [
            self.argv(*first),
            self.argv("new-window", "-d", "-t", "%s:1" % self.name, "-n", WINDOW_RUN, "-c", cwd,
                      shlex.join(serve)),
            self.argv("select-window", "-t", "%s:%s" % (self.name, WINDOW_PI)),
        ]

    def version(self, env=None):
        """Return the (major, minor) tmux version, or None when unknown."""
        try:
            proc = subprocess.run([self.binary, "-V"], env=env, capture_output=True, text=True)
        except OSError:
            return None
        match = re.search(r"(\d+)\.(\d+)", proc.stdout)
        return (int(match.group(1)), int(match.group(2))) if match else None

    def key_commands(self, version):
        """Server options so modified keys (Shift+Enter) reach the agent window.

        `extended-keys-format` exists since tmux 3.5; it is skipped on older or
        unknown versions, where the option would be an error.
        """
        cmds = [
            self.argv("set-option", "-s", "extended-keys", "on"),
            self.argv("set-option", "-as", "terminal-features", "xterm*:extkeys"),
        ]
        if version is not None and version >= CSI_U_VERSION:
            cmds.append(self.argv("set-option", "-s", "extended-keys-format", "csi-u"))
        return cmds

    def look_commands(self, settings, xclip=False):
        """Tabs, status-line look, mouse, clipboard; `xclip` enables drag-to-copy."""
        cmds = [
            self.argv("set-option", "mouse", settings["mouse"]),
            self.argv("set-option", "-g", "set-clipboard", "on"),
            self.argv("set-option", "-wg", "automatic-rename", "off"),
            self.argv("set-option", "-wg", "allow-rename", "off"),
            self.argv("set-option", "status-left-length", "40"),
            self.argv("set-option", "status-left",
                      " #S | #{?client_prefix,%s | ,}" % PREFIX_LABEL),
            self.argv("set-option", "-g", "window-status-separator", ""),
            self.argv("set-option", "-wg", "window-status-format", " #I #W "),
            self.argv("set-option", "-wg", "window-status-current-format", " #I #W "),
            self.argv("set-option", "-g", "status-style",
                      prefix_conditional(STATUS_STYLE, PREFIX_STATUS_STYLE)),
            self.argv("set-option", "-wg", "window-status-style",
                      prefix_conditional(TAB_STYLE, PREFIX_TAB_STYLE)),
            self.argv("set-option", "-wg", "window-status-current-style",
                      prefix_conditional(CURRENT_TAB_STYLE, PREFIX_CURRENT_TAB_STYLE)),
        ]
        if xclip:
            for table in COPY_TABLES:
                cmds.append(self.argv("bind-key", "-T", table, "MouseDragEnd1Pane",
                                      "send-keys", "-X", "copy-pipe-and-cancel",
                                      CLIPBOARD_COPY))
        return cmds

    def _quiet(self, commands):
        """Shell text running ctl commands with their output shown as a tmux message.

        tmux prints `run-shell` output into the active pane (the agent
        window); capturing it here keeps that pane untouched. Always exits 0
        so tmux adds no "returned N" line either.
        """
        notify = shlex.join(self.argv("display-message", "--"))
        body = commands[0] if len(commands) == 1 else "{ %s; }" % " && ".join(commands)
        return 'out=$(%s 2>&1); [ -z "$out" ] || %s "$out"; exit 0' % (body, notify)

    def menu_flags(self, settings, ctl):
        """Flags that let `ctl menu` rebuild the same menu (host-only, internal)."""
        return (key_flags(settings) + ["--menu-items", ",".join(settings["menu_items"])]
                + auto_flags(settings) + ["--tmux", self.binary, "--ctl-cmd", shlex.join(ctl)])

    def menu_command(self, settings, ctl, state=None):
        """The `display-menu` argv for the entries in `menu_items`.

        `state` maps entry names to on/off for the check marks. Every action
        runs through `run-shell`; switches rebuild the menu afterwards so it
        reopens with the new state.
        """
        state = state or {}

        def sh(*extra):
            return shlex.join(list(ctl) + list(extra))
        auto = auto_flags(settings)
        reopen = sh("menu", *self.menu_flags(settings, ctl))

        def switch(*cmd):
            return "run-shell -b " + shlex.quote(self._quiet([sh(*cmd), reopen]))
        run_win = "%s:%s" % (self.name, WINDOW_RUN)
        hold = [("run-shell", "-b", self._quiet([sh("hold")])),
                ("select-window", "-t", run_win), ("display-message", "HOLD")]
        popup = sh("help", *key_flags(settings)) + "; printf 'Press Enter to close'; read -r _"
        commands = {
            "hold": _chain(hold, quoted=True),
            "hold_all": switch("sticky", "toggle"),
            "auto_start": switch("set", "auto_start", "toggle", *auto),
            "auto_end": switch("set", "auto_end", "toggle", *auto),
            "auto_reopen": switch("set", "auto_reopen", "toggle", *auto),
            "help": shlex.join(("display-popup", "-E", popup)),
            "quit": shlex.join(quit_command(self)),
        }
        shortcuts = dict(MENU_SHORTCUTS, hold=_shortcut(settings["hold_key"], "p"),
                         help=_shortcut(settings["help_key"], "?"))
        menu = ["display-menu", "-T", "run-pi"]
        for name in settings["menu_items"]:
            label, why = MENU_TEXT[name]
            if name == "auto_end":
                why %= settings["auto_end_bytes"] or DEFAULT_AUTO_END_BYTES
            mark = CHECK_MARK if state.get(name) else NO_MARK
            menu += ["%s%s - %s" % (mark, label, why), shortcuts[name], commands[name]]
        return self.argv(*menu)

    def ui_commands(self, settings, ctl):
        """Status line and global key bindings; `ctl` is the argv prefix of `run-pi ctl`."""
        def sh(*extra):
            return shlex.join(list(ctl) + list(extra))
        run_win = "%s:%s" % (self.name, WINDOW_RUN)
        hold = [("run-shell", "-b", self._quiet([sh("hold")])), ("select-window", "-t", run_win),
                ("display-message", "HOLD")]
        cmds = [
            self.argv("set-option", "status-interval", "1"),
            self.argv("set-option", "status-right-length", "200"),
            self.argv("set-option", "status-right",
                      status_format(settings, sh("status"))),
        ]
        if settings["prefix"]:
            cmds.append(self.argv("set-option", "prefix", settings["prefix"]))
        popup = sh("help", *key_flags(settings)) + "; printf 'Press Enter to close'; read -r _"
        actions = {"hold": _chain(hold, bound=True),
                   "help": ["display-popup", "-E", popup],
                   "menu": ["run-shell", "-b", self._quiet([sh("menu", *self.menu_flags(settings, ctl))])],
                   "quit": quit_command(self)}
        for action, key_name, chord_name in BINDINGS:
            if settings[key_name]:
                cmds.append(self.argv("bind-key", settings[key_name], *actions[action]))
            if settings[chord_name]:
                cmds.append(self.argv("bind-key", "-n", settings[chord_name],
                                      *actions[action]))
        return cmds

    def attach(self):
        return self.argv("attach-session", "-t", self.name)

    def execute(self, argv, env):
        try:
            proc = subprocess.run(argv, env=env, capture_output=True, text=True)
        except OSError:
            raise TmuxError("cannot execute %s" % self.binary)
        if proc.returncode != 0:
            line = (proc.stderr.strip().splitlines() or ["failed"])[0][:200]
            raise TmuxError("tmux: %s" % line)

    def select(self, window):
        """Select a window by name; failures are ignored (display only)."""
        try:
            subprocess.run(self.argv("select-window", "-t", "%s:%s" % (self.name, window)),
                           capture_output=True)
        except OSError:
            pass
