"""tmux session control: a private server per session with `pi` and `run` windows."""
import re
import shlex
import subprocess

from config import BINDINGS, KEY_NAMES  # build: local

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
STATUS_STYLE = "fg=colour250,bg=colour234"
TAB_STYLE = "fg=colour243,bg=colour238"
CURRENT_TAB_STYLE = "fg=colour231,bg=colour27,bold"


class TmuxError(Exception):
    """A tmux call failed; the message is short and safe to print."""


ACTION_LABELS = {"hold": "pause", "help": "help", "menu": "menu"}


def key_hint(settings):
    """Effective keys, e.g. `C-b: p pause | h help | m menu` (chords follow)."""
    prefixed = ["%s %s" % (settings[k], ACTION_LABELS[a])
                for a, k, _ in BINDINGS if settings[k]]
    chords = ["%s %s" % (settings[c], ACTION_LABELS[a])
              for a, _, c in BINDINGS if settings[c]]
    parts = []
    if prefixed:
        head = "%s: " % settings["prefix"] if settings["prefix"] else ""
        parts.append(head + " | ".join(prefixed))
    parts += chords
    return " | ".join(parts)


def hint_line(settings):
    """Key hints and effective approval settings, shown in the status line."""
    state = "start=%s end=%s reopen=%s" % (
        settings["auto_start"], settings["auto_end_bytes"], settings["auto_reopen"])
    if settings["auto_max_steps"]:
        state += " max=%d" % settings["auto_max_steps"]
    keys = key_hint(settings)
    return "%s | %s" % (keys, state) if keys else state


def status_format(settings, status_cmd):
    """status-right text; the key hint is highlighted while the prefix is held."""
    keys = key_hint(settings)
    state = hint_line(settings)[len(keys):].lstrip(" |")
    if keys:
        keys = "#{?client_prefix,#[reverse]%s#[noreverse],%s}" % (keys, keys)
        text = "%s | %s" % (keys, state)
    else:
        text = state
    return "%s #(%s)" % (text, status_cmd)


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
            self.argv("set-option", "status-left", " #S | "),
            self.argv("set-option", "-g", "window-status-separator", ""),
            self.argv("set-option", "-wg", "window-status-format", " #I #W "),
            self.argv("set-option", "-wg", "window-status-current-format", " #I #W "),
            self.argv("set-option", "-g", "status-style", STATUS_STYLE),
            self.argv("set-option", "-wg", "window-status-style", TAB_STYLE),
            self.argv("set-option", "-wg", "window-status-current-style", CURRENT_TAB_STYLE),
        ]
        if xclip:
            for table in COPY_TABLES:
                cmds.append(self.argv("bind-key", "-T", table, "MouseDragEnd1Pane",
                                      "send-keys", "-X", "copy-pipe-and-cancel",
                                      CLIPBOARD_COPY))
        return cmds

    def ui_commands(self, settings, ctl):
        """Status line and global key bindings; `ctl` is the argv prefix of `run-pi ctl`."""
        def sh(*extra):
            return shlex.join(list(ctl) + list(extra))
        notify = shlex.join(self.argv("display-message", "--"))

        def quiet(*extra):
            """Shell text running ctl with its output shown as a tmux message.

            tmux prints `run-shell` output into the active pane (the agent
            window); capturing it here keeps that pane untouched. Always exits 0
            so tmux adds no "returned N" line either.
            """
            return 'out=$(%s 2>&1); [ -z "$out" ] || %s "$out"; exit 0' % (sh(*extra), notify)

        run_win = "%s:%s" % (self.name, WINDOW_RUN)
        hold = [("run-shell", "-b", quiet("hold")), ("select-window", "-t", run_win),
                ("display-message", "HOLD")]
        cmds = [
            self.argv("set-option", "status-interval", "1"),
            self.argv("set-option", "status-right-length", "120"),
            self.argv("set-option", "status-right",
                      status_format(settings, sh("status"))),
        ]
        if settings["prefix"]:
            cmds.append(self.argv("set-option", "prefix", settings["prefix"]))
        keys = ["--%s" % k.replace("_", "-") for k in KEY_NAMES]
        flags = []
        for flag, name in zip(keys, KEY_NAMES):
            flags += [flag, settings[name] or "none"]
        popup = sh("help", *flags) + "; printf 'Press Enter to close'; read -r _"
        popup_cmd = ("display-popup", "-E", popup)
        items = [
            ("Hold next step", _shortcut(settings["hold_key"], "p"), _chain(hold, quoted=True)),
            ("Hold all steps: on", "o", "run-shell -b %s" % shlex.quote(quiet("sticky", "on"))),
            ("Hold all steps: off", "f", "run-shell -b %s" % shlex.quote(quiet("sticky", "off"))),
            ("Help", _shortcut(settings["help_key"], "?"), shlex.join(popup_cmd)),
        ]
        menu = ["display-menu", "-T", "run-pi"]
        for label, key, command in items:
            menu += [label, key, command]
        actions = {"hold": _chain(hold, bound=True), "help": list(popup_cmd), "menu": menu}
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
