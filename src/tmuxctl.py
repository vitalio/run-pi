"""tmux session control: a private server per session with `pi` and `run` windows."""
import re
import shlex
import subprocess
import unicodedata

from config import BINDINGS, DEFAULT_AUTO_END_BYTES, KEY_NAMES  # build: local
from config import DEFAULT_LABEL  # build: local
from config import SCHEMA, raw_value  # build: local
from runcli import step_interrupt_available  # build: local

WINDOW_PI = "agent"
WINDOW_RUN = "run"
WINDOW_SHELL = "shell"
# Split with shell on: hidden window holding the collapsed panes (no tab of its own).
WINDOW_HOLD = "collapsed"
CSI_U_VERSION = (3, 5)
HISTORY_LIMIT = "50000"
# tmux refuses a command line above about 16 KB ("command too long"); a batch
# is split into invocations of at most this many argv bytes.
BATCH_BYTES = 12000
STATE_OPTION = "@runpi_state"
# Attention order for the goto key: the states that wait for the operator.
# `working` and `running` never ask for the operator.
ATTENTION_ORDER = ("confirm", "reply")
# States shown as a status line card: only a step card waiting for a decision;
# a model waiting for a reply shows only its tab label.
CARD_STATES = ("confirm",)
# Focus lock: session option, set while the lock is on. The icon is drawn only
# on the window or pane in front, so the lock follows the active one.
LOCK_OPTION = "@runpi_lock"
# Manual focus: session option, set while focus = manual (launch value or
# `ctl set focus`), so the shell key can follow the focus rules in tmux.
MANUAL_OPTION = "@runpi_manual"
# Lock icon: a squared key (U+26BF), one cell wide in a live tmux; wide emoji
# such as the padlock (U+1F512) take two cells.
LOCK_GLYPH = "\u26bf"
# Pause request: session option set by `ctl hold` while a requested pause
# applies; the broker clears it once the end card waits or the step ends.
PAUSE_OPTION = "@runpi_pause"
# Open help popup and open menu: session options set while the window is
# open, by the help chain (`help_popup`) and by `ctl menu` around display-menu.
HELP_OPTION = "@runpi_help"
MENU_OPTION = "@runpi_menu"


def icons_format(front):
    """Icons shown before the name in tabs and pane titles while `front` holds.

    Add later icons here.
    """
    return "#{?#{&&:#{%s},%s},%s ,}" % (LOCK_OPTION, front, LOCK_GLYPH)


# Icons of a tab that is always in front (the current window tab).
ICONS_FORMAT = icons_format("1")
# Tab label: a state mark, the icons, the name, then the state in brackets when one is set.
# Collapsed tabs (a window that is not current, a hidden pane) start with a low
# bar like a minimized window (U+2581), one cell wide in a live tmux, so the
# bar stays aligned; expanded tabs carry no mark.
COLLAPSED_GLYPH = "\u2581"
COLLAPSED_MARK = COLLAPSED_GLYPH + " "


def _state_label():
    """` [state]` in the style of the tab or title around it; empty without a state."""
    return "#{?#{%s}, [#{%s}],}" % (STATE_OPTION, STATE_OPTION)


def _tab_label(mark, icons, name):
    """Tab label text; the state label keeps the tab style."""
    return " %s%s%s%s " % (mark, icons, name, _state_label())


def _waiting_card(name):
    """Status line card ` name: state ` padded in the card style, then a space.

    Empty unless the state is a card state (`CARD_STATES`).
    """
    return "#{?%s,#[%s]%s#[default]%s,}" % (
        _any_state(CARD_STATES), CARD_STYLE, CARD_TEXT % (name, "#{%s}" % STATE_OPTION),
        CARD_GAP)


def card_badge(name, state):
    """Plain text of the waiting card for `name` in `state`, with its trailing space."""
    return CARD_TEXT % (name, state) + CARD_GAP


# Split layout: pane option naming the pane (agent, run, shell); the pane border
# title, the status line cards and the split tab bar read it next to the pane state.
PANE_NAME_OPTION = "@runpi_name"


def _each_pane(item):
    """Format looping over every pane of every window (collapsed panes included)."""
    panes = "#{P:%s,%s}" % (item, item)
    return "#{W:%s,%s}" % (panes, panes)


PANE_ID_RE = re.compile(r"^%\d+$")
COPY_TABLES = ("copy-mode", "copy-mode-vi")
COPY_MODE_CONDITION = "#{==:#{pane_mode},copy-mode}"
CLIPBOARD_COPY = "xclip -selection clipboard -in"


def _if(target, condition, yes, no=None):
    """`if-shell -F` on `target`: the command string `yes` while `condition` holds, else `no`.

    `no` None runs nothing when the condition is false.
    """
    return ("if-shell", "-F", "-t", target, condition, yes) + (() if no is None else (no,))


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


# Status bar look from the Dracula palette; every style below is built from
# these constants only. Bar, inactive tabs and the active tab differ pairwise;
# collapsed tabs share the inactive tab style and differ only by their glyph.
# While the tmux prefix is held the prefix name is padded and highlighted like a
# tab and the hint key letters turn bold; the bar and tab colors never change.
DRACULA_BACKGROUND = "#282a36"
DRACULA_CURRENT_LINE = "#44475a"
DRACULA_FOREGROUND = "#f8f8f2"
DRACULA_PURPLE = "#bd93f9"
DRACULA_PINK = "#ff79c6"
DRACULA_ORANGE = "#ffb86c"
DRACULA_CYAN = "#8be9fd"
DRACULA_YELLOW = "#f1fa8c"
BAR_BG = DRACULA_BACKGROUND
STATUS_STYLE = "fg=%s,bg=%s" % (DRACULA_FOREGROUND, BAR_BG)
TAB_STYLE = "fg=%s,bg=%s" % (DRACULA_FOREGROUND, DRACULA_CURRENT_LINE)
CURRENT_TAB_STYLE = "fg=%s,bg=%s,bold" % (DRACULA_BACKGROUND, DRACULA_PURPLE)
# Styles used inside `#{?client_prefix,...}` separate attributes with spaces:
# a comma would end the conditional branch.
PREFIX_NAME_STYLE = "fg=%s bg=%s bold" % (DRACULA_BACKGROUND, DRACULA_PINK)
# Hint key letters: underlined bar text, no color or background; they turn bold
# while the prefix is held.
HINT_KEY_STYLE = "underscore#{?client_prefix, bold,}"
# Status line indicator label while auto-start or auto-end confirms steps by itself.
AUTO_STYLE = "fg=%s,bg=%s,bold" % (DRACULA_BACKGROUND, DRACULA_ORANGE)
AUTO_TEXT = " auto "
AUTO_MARK = "#[%s]%s#[default]" % (AUTO_STYLE, AUTO_TEXT)
# Hint word of a switch that is on (lock, zoom, shell, pause): bold dark text on
# cyan, padded by one space inside its background so neighboring highlights,
# the auto indicator and the prefix label stay apart. Attributes take spaces:
# the style sits inside `#{?...}`.
HINT_ACTIVE_STYLE = "fg=%s bg=%s bold" % (DRACULA_BACKGROUND, DRACULA_CYAN)
# Status line card (`CARD_STATES`): bold dark text on yellow, padded by one space
# inside its background like the held prefix name; the only yellow on the bar.
# Tab and pane title state labels carry no style of their own. Attributes take
# spaces: the card sits inside `#{?...}`.
CARD_STYLE = "fg=%s bg=%s bold" % (DRACULA_BACKGROUND, DRACULA_YELLOW)
# Card text inside the card style (name, state), and the space after the card.
CARD_TEXT = " %s: %s "
CARD_GAP = " "


def _any_state(states):
    """Condition true while the state option holds one of `states`."""
    tests = ["#{==:#{%s},%s}" % (STATE_OPTION, s) for s in states]
    condition = tests[0]
    for test in tests[1:]:
        condition = "#{||:%s,%s}" % (condition, test)
    return condition


# Status line cards in front of the key hint: one per window (split: per named
# pane) in a card state; other states never show on the bar.
WAITING_CARDS = "#{W:%s,%s}" % ((_waiting_card("#W"),) * 2)
PANE_WAITING_CARDS = _each_pane(_waiting_card("#{%s}" % PANE_NAME_OPTION))
# Thin line between two neighboring tabs on the bar background, in a muted
# color that differs from the bar color.
TAB_SEPARATOR = "#[fg=%s]\u2502#[default]" % DRACULA_CURRENT_LINE
# Tabs layout: every window entry draws its own style and, unless it is the
# first entry, the separator in front of it (the window styles stay default and
# tmux adds no window separator), so a hidden entry leaves no stray separator.
# The shell window draws its tab only while it is the current window.
SHELL_WINDOW_CONDITION = "#{==:#{window_name},%s}" % WINDOW_SHELL


def _window_tab(style, mark, icons):
    """Window tab in `style` (inside a conditional, so attributes take spaces)."""
    style = style.replace(",", " ")
    return "#{?window_start_flag,,%s}#[%s]%s#[default]" % (
        TAB_SEPARATOR, style, _tab_label(mark, icons, "#W"))


TAB_FORMAT = "#{?%s,,%s}" % (SHELL_WINDOW_CONDITION,
                             _window_tab(TAB_STYLE, COLLAPSED_MARK, ""))
CURRENT_TAB_FORMAT = _window_tab(CURRENT_TAB_STYLE, "", ICONS_FORMAT)


def _active_style(condition):
    """Active tab style while `condition` holds, else the inactive tab style.

    The styles sit inside `#{?...}`, so their attributes are separated by spaces.
    """
    return "#{?%s,%s,%s}" % (condition, CURRENT_TAB_STYLE.replace(",", " "),
                             TAB_STYLE.replace(",", " "))


# Split layout: the pane title marks the active pane like the active tab and
# the other one like an inactive tab. Border lines keep one color.
PANE_TITLE_STYLE = _active_style("pane_active")
PANE_BORDER_STYLE = "fg=%s" % DRACULA_CURRENT_LINE
# Split layout tab bar: one tab per named pane in the fixed order agent, run,
# shell, drawn in the window list entry of the agent window with the same label
# as a window tab. A tab is expanded while its pane is shown
# (in the agent window and, while that window is zoomed, the active pane),
# else collapsed (marked like a collapsed window tab); every tab after the
# first starts with the tab separator. Its style follows the
# pane title: the active pane of the agent window gets the active tab style,
# every other pane (expanded or collapsed) the inactive one. Each tab is a user
# range named after the pane, so a click reaches `MouseDown1Status` with that
# name in `mouse_status_range`. `default` comes first: it would also reset the
# range. Other windows (the holding window) draw no entry. The shell tab is
# drawn only while the shell is open, that is while its pane is not held.
SPLIT_TABS = (WINDOW_PI, WINDOW_RUN, WINDOW_SHELL)
HELD_CONDITION = "#{==:#{window_name},%s}" % WINDOW_HOLD
PANE_ZOOM_SHOWN = "#{?window_zoomed_flag,#{pane_active},1}"
# View conditions the broker focus commands (`Tmux.auto_command`,
# `Tmux.step_command`, `Tmux.end_command`) check on a pane when they run.
NOT_ZOOMED_CONDITION = "#{?window_zoomed_flag,0,1}"
ZOOMED_CONDITION = "#{window_zoomed_flag}"
NOT_HELD_CONDITION = "#{!=:#{window_name},%s}" % WINDOW_HOLD
INACTIVE_CONDITION = "#{?pane_active,0,1}"
# The shell process has exited; `remain-on-exit` keeps its pane (and pane id).
DEAD_CONDITION = "#{pane_dead}"
# The pane is the one a zoomed window shows.
SHOWN_ALONE_CONDITION = "#{&&:#{window_zoomed_flag},#{pane_active}}"
# Tabs, checked on the current window: not the shell window; the run window.
NOT_SHELL_WINDOW_CONDITION = "#{!=:#{window_name},%s}" % WINDOW_SHELL
RUN_WINDOW_CONDITION = "#{==:#{window_name},%s}" % WINDOW_RUN
# Hiding the shell follows the focus: focus = auto and the lock off.
FOLLOW_CONDITION = "#{?#{||:#{%s},#{%s}},0,1}" % (LOCK_OPTION, MANUAL_OPTION)
# The run window or pane is active: a card waits or a step runs.
RUN_ACTIVE_CONDITION = "#{||:#{==:#{%s},confirm},#{==:#{%s},running}}" % (
    STATE_OPTION, STATE_OPTION)
PANE_EXPANDED = "#{?%s,0,%s}" % (HELD_CONDITION, PANE_ZOOM_SHOWN)
PANE_CURRENT = "#{?%s,0,#{pane_active}}" % HELD_CONDITION
PANE_TAB_STYLE = _active_style(PANE_CURRENT)
PANE_ICONS = icons_format(PANE_CURRENT)
PANE_BORDER_FORMAT = "#[%s] %s#{%s}%s #[default]" % (
    PANE_TITLE_STYLE, PANE_ICONS, PANE_NAME_OPTION, _state_label())
PANE_TAB_MARK = "#{?%s,,%s}" % (PANE_EXPANDED, COLLAPSED_MARK)


def _pane_tab(name):
    """Tab of the pane named `name`; empty for every other pane.

    Every tab after the first of `SPLIT_TABS` starts with the tab separator.
    """
    separator = "" if name == SPLIT_TABS[0] else TAB_SEPARATOR
    tab = "#[default]%s#[range=user|%s]#[%s]%s#[norange default]" % (
        separator, name, PANE_TAB_STYLE,
        _tab_label(PANE_TAB_MARK, PANE_ICONS, name))
    if name == WINDOW_SHELL:
        tab = "#{?%s,,%s}" % (HELD_CONDITION, tab)
    return "#{?#{==:#{%s},%s},%s,}" % (PANE_NAME_OPTION, name, tab)


SPLIT_TAB_FORMAT = "#{?#{==:#{window_name},%s},%s,}" % (
    WINDOW_PI, "".join(_each_pane(_pane_tab(n)) for n in SPLIT_TABS))
TAB_CLICK_KEY = "MouseDown1Status"
TAB_RANGE_CONDITION = "#{==:#{mouse_status_range},%s}"


# Formats around one `%s` text, which stays outside the conditionals (a key
# name may contain a comma). The prefix name is a padded label without its
# colon while the prefix is held, else plain text with a colon; a key letter
# is underlined, and bold while the prefix is held; its colors never change.
PREFIX_NAME_MARK = "#{?client_prefix,#[%s] ,}%%s#{?client_prefix, #[default],:}" % (
    PREFIX_NAME_STYLE)
PREFIX_KEY_MARK = "#[%s]%%s#[default]" % HINT_KEY_STYLE
MODIFIERS = {"C": "Ctrl", "M": "Alt", "S": "Shift"}


CHECK_MARK = "\u2713 "
NO_MARK = "  "
# Menu entry -> (label, one-line explanation); the menu shows both in one row.
MENU_TEXT = {
    "hold": ("Hold next step", "pause before the next step runs"),
    "goto": ("Go to waiting window", "select the window that needs attention"),
    "interrupt": ("Interrupt step", "stop the running step"),
    "hold_all": ("Hold every step", "pause before each step until turned off"),
    "auto_start": ("Auto-start", "skip Enter on a START STEP without findings"),
    "auto_end": ("Auto-end", "confirm END STEP when the output is %s"),
    "auto_reopen": ("Auto-reopen", "reopen a completed session without asking"),
    "focus": ("Auto-focus", "show the window or pane that needs input"),
    "lock": ("Lock focus", "keep the window or pane in front until unlocked"),
    "shell": ("Shell", "open the shell or hide it again"),
    "zoom": ("Zoom pane", "zoom the active pane to the whole window and back"),
    "settings": ("Settings", "effective values and their sources"),
    "help": ("Help", "key bindings and settings"),
    "quit": ("Quit", "stop the agent and close the session"),
}
AUTO_FLAGS = (("--auto-start", "auto_start"), ("--auto-end-bytes", "auto_end_bytes"),
              ("--auto-reopen", "auto_reopen"))
# Launch values of every setting the menu can switch for the session.
SWITCH_FLAGS = AUTO_FLAGS + (("--focus", "focus"),)
# Launch values `ctl status` merges with the session overrides.
STATUS_FLAGS = AUTO_FLAGS + (("--auto-max-steps", "auto_max_steps"),)


class TmuxError(Exception):
    """A tmux call failed; the message is short and safe to print."""


ACTION_LABELS = {"hold": "pause", "goto": "goto", "interrupt": "interrupt", "help": "help",
                 "menu": "menu", "quit": "quit", "shell": "shell", "zoom": "zoom",
                 "lock": "lock"}
ZOOM_COMMAND = ("resize-pane", "-Z")
INTERRUPT_PROMPT = "Interrupt the running step? (y/n)"
QUIT_PROMPT = "Quit %s and stop the agent? (y/n)"


def readable_key(name):
    """tmux key name in words: `C-b` -> `Ctrl+b`, `M-S-F5` -> `Alt+Shift+F5`."""
    mods = []
    while len(name) > 2 and name[0] in MODIFIERS and name[1] == "-":
        mods.append(MODIFIERS[name[0]])
        name = name[2:]
    return "+".join(mods + [name])


def _hint(key, action, mark, active=None):
    """`pause` with `mark` around the first letter when it is the key, else `Alt+x:pause`.

    With `active` (a tmux condition) the whole word is drawn in the active hint
    style, padded by one space, while the condition holds; the style is set
    again after the key mark, which ends with `#[default]`. The key text stays
    outside the conditionals (a key name may contain a comma).
    """
    label = ACTION_LABELS[action]
    if len(key) == 1 and label.startswith(key):
        key_text, rest = key, label[1:]
    else:
        key_text, rest = readable_key(key), ":" + label
    if not active:
        return mark % key_text + rest
    style = "#{?%s,#[%s],}" % (active, HINT_ACTIVE_STYLE)
    return "#{?%s,#[%s] ,}%s%s%s#{?%s, #[default],}" % (
        active, HINT_ACTIVE_STYLE, mark % key_text, style, rest, active)


def platform_bindings():
    """BINDINGS this system supports: interrupt only with `step_interrupt_available`."""
    return [b for b in BINDINGS if b[0] != "interrupt" or step_interrupt_available()]


def active_bindings(settings, split=False):
    """`platform_bindings` bound here: shell only with shell = on, zoom only in split."""
    return [b for b in platform_bindings()
            if (b[0] != "shell" or settings["shell"] == "on") and (b[0] != "zoom" or split)]


def menu_letter(settings, name):
    """display-menu key of entry `name`: the prefix key of its action when one character.

    Menu-only entries and actions bound only by a chord (or by a longer key
    name) get none; an empty key shows no letter in the menu.
    """
    key = next((settings[k] for a, k, _ in BINDINGS if a == name), None)
    return key if key and len(key) == 1 else ""


def key_hint(settings, key_mark="%s", prefix_mark="%s:", split=False, active=None,
             actions=None):
    """Effective keys, e.g. `Ctrl+b: pause goto interrupt help menu quit`.

    `prefix_mark` wraps the prefix name (with its colon) and `key_mark` each
    key pressed after the prefix (the first letter of its word); chords need
    no prefix, stay unmarked and follow after `|`. `split` adds the zoom key
    of the split layout; `shell = on` adds the shell key for any mouse value
    (the shell tab is hidden until the key opens it). `active` maps actions
    to the tmux condition that highlights their word (`hint_conditions`).
    `actions` keeps only the hints of those actions.
    """
    active = active or {}
    bindings = [b for b in active_bindings(settings, split)
                if actions is None or b[0] in actions]
    prefixed = [_hint(settings[k], a, key_mark, active.get(a))
                for a, k, _ in bindings if settings[k]]
    chords = [_hint(settings[c], a, "%s", active.get(a)) for a, _, c in bindings if settings[c]]
    parts = []
    if prefixed:
        head = (prefix_mark % readable_key(settings["prefix"]) + " "
                if settings["prefix"] else "")
        parts.append(head + " ".join(prefixed))
    parts += chords
    return " | ".join(parts)


def size_limit(limit):
    """Byte limit in short form: `<50KB`, `<1MB`, `<1500B`; `0` is `off` (1KB = 1000 bytes)."""
    if not limit:
        return "off"
    for unit, size in (("MB", 1000000), ("KB", 1000)):
        if limit % size == 0:
            return "<%d%s" % (limit // size, unit)
    return "<%dB" % limit


def elapsed_text(seconds):
    """Elapsed time as `m:ss`, or `h:mm:ss` from one hour; negative counts as 0."""
    minutes, secs = divmod(max(int(seconds), 0), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return "%d:%02d:%02d" % (hours, minutes, secs)
    return "%d:%02d" % (minutes, secs)


# Hold state texts on the status line (`hold_label`), joined by `STATE_SEPARATOR`.
HOLD_TEXT = "HOLD"
HOLD_ALL_TEXT = "HOLD all"
HOLD_LIMIT_TEXT = "HOLD all (auto limit reached)"
AUTO_LEFT_TEXT = "auto %d left"
STATE_SEPARATOR = " | "
# Wait clock the compact threshold leaves room for: just under one hour.
RESERVE_WAIT_SECONDS = 59 * 60 + 59


def hold_label(sticky, limit_reached, held, auto_left):
    """Hold state text: the sticky hold, or HOLD and the auto steps left (None: no counter)."""
    if sticky:
        return HOLD_LIMIT_TEXT if limit_reached else HOLD_ALL_TEXT
    parts = [HOLD_TEXT] if held else []
    if auto_left is not None:
        parts.append(AUTO_LEFT_TEXT % auto_left)
    return STATE_SEPARATOR.join(parts)


def state_text(settings):
    """Approval settings in words, e.g. `auto-start: off | auto-end: <20KB`."""
    parts = ["auto-start: %s" % settings["auto_start"],
             "auto-end: %s" % size_limit(settings["auto_end_bytes"]),
             "auto-reopen: %s" % settings["auto_reopen"]]
    if settings["auto_max_steps"]:
        parts.append("auto-max: %d steps" % settings["auto_max_steps"])
    return " | ".join(parts)


def hint_line(settings, split=False):
    """Plain-text key hints and approval settings (printed at launch)."""
    keys = key_hint(settings, split=split)
    return "%s | %s" % (keys, state_text(settings)) if keys else state_text(settings)


def hint_conditions(split=False):
    """tmux condition per action whose hint word is highlighted while it holds.

    The status line is drawn for the current window: the lock, pause, help
    and menu session options, the zoom flag, and the open shell (the shell
    window is current in tabs; in split its pane sits in the agent window,
    not held).
    """
    shell_pane = "#{?#{==:#{%s},%s},1,}" % (PANE_NAME_OPTION, WINDOW_SHELL)
    shell = "#{P:%s,%s}" % (shell_pane, shell_pane) if split else SHELL_WINDOW_CONDITION
    return {"hold": "#{%s}" % PAUSE_OPTION, "lock": "#{%s}" % LOCK_OPTION,
            "help": "#{%s}" % HELP_OPTION, "menu": "#{%s}" % MENU_OPTION,
            "zoom": "#{window_zoomed_flag}", "shell": shell}


def state_reserve_text(settings):
    """Widest waiting card and live state the compact threshold leaves room for.

    The card of the longest name in a card state, then the auto marker, the
    longest hold text (the most auto steps left are `auto_max_steps`) and
    an hour-long wait clock, spaced as status-right draws them.
    """
    card = max((card_badge(n, s) for n in SPLIT_TABS for s in CARD_STATES), key=display_width)
    holds = [hold_label(True, True, False, None)]
    if settings["auto_max_steps"]:
        holds.append(hold_label(False, False, True, settings["auto_max_steps"]))
    hold = max(holds, key=display_width)
    return "%s%s %s%s%s" % (card, AUTO_TEXT, hold, STATE_SEPARATOR,
                            elapsed_text(RESERVE_WAIT_SECONDS))


def compact_threshold(settings, left_width, split=False):
    """Client width below which the status line shows only the menu hint.

    The full plain key hint, the status-left width and the card and live
    state reserve, with the space between hints and state.
    """
    hints = display_width(key_hint(settings, split=split))
    return left_width + hints + 1 + display_width(state_reserve_text(settings))


def _branch(text):
    """`text` as a `#{?...}` branch: commas outside nested formats become `#,`."""
    out, depth, i = [], 0, 0
    while i < len(text):
        if text.startswith("#{", i):
            depth += 1
            out.append("#{")
            i += 2
            continue
        c = text[i]
        if c == "}" and depth:
            depth -= 1
        out.append("#," if c == "," and not depth else c)
        i += 1
    return "".join(out)


def status_format(settings, status_cmd, split=False, left_width=0):
    """status-right text: key hints, then the live state printed by `status_cmd`.

    The prefix name is highlighted while the prefix is held, and the words
    lock, zoom, shell and pause while their state holds. The
    auto marker, hold state and the time since the last model answer come
    from `status_cmd` on every refresh (status-interval 1), so session
    changes from the menu show up without a restart and the clock ticks; a
    space (not `|`) separates them so an empty state leaves no dangling
    separator. While the client is narrower than `compact_threshold`
    (`left_width` is the status-left width) only the menu hint shows, and
    tmux switches on resize; without a menu key or chord the full hints
    always show.
    """
    conditions = hint_conditions(split)
    keys = key_hint(settings, PREFIX_KEY_MARK, PREFIX_NAME_MARK, split, conditions)
    menu = key_hint(settings, PREFIX_KEY_MARK, PREFIX_NAME_MARK, split, conditions, ("menu",))
    if menu and menu != keys:
        keys = "#{?#{e|<:#{client_width},%d},%s,%s}" % (
            compact_threshold(settings, left_width, split), _branch(menu), _branch(keys))
    return "%s #(%s)" % (keys, status_cmd) if keys else "#(%s)" % status_cmd


def key_flags(settings):
    """`--<key> VALUE` flags carrying the effective key settings to `ctl`."""
    flags = []
    for name in KEY_NAMES:
        flags += ["--%s" % name.replace("_", "-"), settings[name] or "none"]
    return flags


def help_flags(settings):
    """Key flags plus `--help-file PATH` when set: what `ctl help` needs."""
    path = settings["help_file"]
    return key_flags(settings) + (["--help-file", path] if path else [])


def settings_flags(settings):
    """`--<key> VALUE` flags for the values a launch flag set, for `ctl config`."""
    sources = settings.get("sources", {})
    return [x for key in SCHEMA if sources.get(key) == "flag"
            for x in ("--%s" % key.replace("_", "-"), raw_value(settings[key]))]


def switch_flags(settings):
    """Launch values of the settings the menu can switch (unset ones are omitted)."""
    return [x for flag, key in SWITCH_FLAGS if settings[key] is not None
            for x in (flag, str(settings[key]))]


def status_flags(settings):
    """Launch values `ctl status` merges with the session overrides."""
    return [x for flag, key in STATUS_FLAGS for x in (flag, str(settings[key]))]


def pick_attention(rows):
    """Window name for the goto key from (name, state) rows: confirm, then reply."""
    states = list(rows)
    for want in ATTENTION_ORDER:
        for name, state in states:
            if state == want:
                return name
    return None


def resolve_layout(settings, columns):
    """Layout for this launch: `auto` is `split` when `columns` (checked once) is wide enough."""
    if settings["layout"] != "auto":
        return settings["layout"]
    wide = columns is not None and columns >= settings["split_min_cols"]
    return "split" if wide else "tabs"


def panes_from(agent, run, shell=None):
    """Pane id map of the split layout (shell only with shell = on); ids must look like `%N`."""
    panes = {WINDOW_PI: agent, WINDOW_RUN: run}
    if shell is not None:
        panes[WINDOW_SHELL] = shell
    for pane in panes.values():
        if not PANE_ID_RE.match(pane):
            raise TmuxError("tmux: unexpected pane id %r" % pane[:20])
    return panes


def parse_panes(text):
    """`AGENT,RUN[,SHELL]` pane ids (the `--panes` flag value) to a pane id map."""
    parts = text.split(",")
    if len(parts) not in (2, 3):
        raise TmuxError("--panes expects AGENT,RUN[,SHELL] pane ids")
    return panes_from(*parts)


def pane_flags(panes):
    """`--panes AGENT,RUN[,SHELL]` for ctl in the split layout; empty in tabs."""
    return ["--panes", ",".join(panes[w] for w in SPLIT_TABS if w in panes)] if panes else []


def format_literal(text):
    """`text` shown literally where tmux expands formats (menus, run-shell): `#` doubled."""
    return text.replace("#", "##")


def strftime_literal(text):
    """`text` shown literally where tmux also applies strftime (status-left, prompts)."""
    return format_literal(text).replace("%", "%%")


def display_width(text):
    """Terminal cells of `text`: wide characters take two, combining marks none."""
    return sum(0 if unicodedata.combining(c) else
               2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def confirm_command(prompt, commands):
    """`confirm-before` running the tmux command list `commands` after `y`."""
    return ["confirm-before", "-p", prompt, _chain(commands, quoted=True)]


def help_popup(ctl, settings):
    """Commands showing the key help in the viewer (`ctl help --popup`).

    The help option is set before `display-popup -E` and cleared after it; tmux
    runs the rest of the chain only once the popup closes, so the hint
    highlights `help` while it is open. Without `-t` the options apply to the
    current session, the only one on this server. Join with `_chain`.
    """
    return [("set-option", HELP_OPTION, "1"),
            ("display-popup", "-E",
             shlex.join(list(ctl) + ["help", "--popup"] + help_flags(settings))),
            ("set-option", "-u", HELP_OPTION)]


def settings_popup(ctl, settings):
    """`display-popup` argv of the settings in the viewer (`ctl config --popup`)."""
    return ["display-popup", "-E", "-w", "90%", "-h", "90%",
            shlex.join(list(ctl) + ["config", "--popup"] + list(settings_flags(settings)))]


def quit_command(tmux, label):
    return confirm_command(strftime_literal(QUIT_PROMPT % label),
                           [["kill-session", "-t", tmux.name]])


class Tmux:
    def __init__(self, session, binary="tmux", panes=None):
        """`panes` maps agent/run to pane ids in the split layout; None means tabs."""
        self.binary = binary
        self.session = session
        self.name = "run-pi-" + session
        self.panes = panes

    def argv(self, *args):
        return [self.binary, "-L", self.name] + list(args)

    @staticmethod
    def _exit_report(command, label):
        """Shell text: run `command`; on a non-zero status name it and wait for Enter."""
        return ("%s; rc=$?; if [ $rc -ne 0 ]; then printf '%%s: exited with "
                "status %%s; press Enter\\n' %s $rc; read -r _; fi"
                % (shlex.join(command), shlex.quote(label)))

    def pane_shell(self, runner, label=DEFAULT_LABEL):
        """Shell text for window 0: run the command, report failure, end the session."""
        kill = shlex.join(self.argv("kill-session", "-t", self.name))
        return "%s; %s" % (self._exit_report(runner, label), kill)

    def run_shell(self, serve, label=DEFAULT_LABEL):
        """Shell text for the run pane: keep a failed broker's output until Enter.

        A zero exit (normal shutdown) closes the pane without a prompt.
        """
        return self._exit_report(serve, "%s %s" % (label, WINDOW_RUN))

    def start_commands(self, runner, serve, cwd, split_ratio=None, shell=None,
                       label=DEFAULT_LABEL):
        """Return the tmux argv lists that create the windows (agent window selected).

        The run window is created detached and the agent window is selected
        explicitly, so focus starts on the agent output. With `split_ratio`
        (percent of the width for the agent) the run pane is split off the
        agent window to the right instead, detached so the agent pane keeps
        the focus; both creating commands then print their pane id.
        With `shell` (the argv of the operator shell) a detached window also
        started in `cwd` comes before the run window or pane: `shell` at index 2
        in tabs, the holding window `collapsed` in split, which prints the
        shell pane id, so that id is known before the broker in the run pane
        starts. `label` names the exit messages of the agent window and of the
        run pane, which keeps a failed broker's output on screen until Enter.
        """
        print_id = ["-P", "-F", "#{pane_id}"] if split_ratio else []
        # history-limit must be set before the first pane exists, so it shares
        # one tmux invocation with new-session (start-server keeps it alive).
        first = _chain([
            ["start-server"],
            ["set-option", "-g", "history-limit", HISTORY_LIMIT],
            ["new-session", "-d", "-s", self.name, "-n", WINDOW_PI, "-c", cwd]
            + print_id + [self.pane_shell(runner, label)],
        ])
        if split_ratio:
            run = self.argv("split-window", "-h", "-d", "-l", "%d%%" % (100 - split_ratio),
                            "-t", self._window(WINDOW_PI), "-c", cwd, *print_id,
                            self.run_shell(serve, label))
        else:
            run = self.argv("new-window", "-d", "-t", "%s:1" % self.name, "-n", WINDOW_RUN,
                            "-c", cwd, self.run_shell(serve, label))
        cmds = [self.argv(*first)]
        if shell:
            name, index = (WINDOW_HOLD, 1) if split_ratio else (WINDOW_SHELL, 2)
            cmds.append(self.argv("new-window", "-d", "-t", "%s:%d" % (self.name, index),
                                  "-n", name, "-c", cwd, *print_id, shlex.join(shell)))
        return cmds + [run, self.argv("select-window", "-t", self._window(WINDOW_PI))]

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

    def status_left(self, settings):
        """status-left text: ` <label>-<session> | `."""
        return " %s-%s | " % (settings["label"], self.session)

    def look_commands(self, settings, xclip=False):
        """Tabs, pane borders and tab clicks (split), status-line look, mouse, clipboard.

        `xclip` enables drag-to-copy. Both layouts draw the tab styles and
        separators inside the tab formats (a tab per pane in split, a tab per
        window in tabs), so the window entries keep the default style and
        windows get no separator.
        """
        tab_format, current_format = ((SPLIT_TAB_FORMAT, SPLIT_TAB_FORMAT) if self.panes
                                      else (TAB_FORMAT, CURRENT_TAB_FORMAT))
        left = self.status_left(settings)
        cmds = [
            self.argv("set-option", "mouse", settings["mouse"]),
            self.argv("set-option", "-g", "set-clipboard", "on"),
            self.argv("set-option", "-wg", "automatic-rename", "off"),
            self.argv("set-option", "-wg", "allow-rename", "off"),
            self.argv("set-option", "status-left-length", str(display_width(left))),
            self.argv("set-option", "status-left", strftime_literal(left)),
            self.argv("set-option", "-g", "window-status-separator", ""),
            self.argv("set-option", "-wg", "window-status-format", tab_format),
            self.argv("set-option", "-wg", "window-status-current-format", current_format),
            self.argv("set-option", "-g", "status-style", STATUS_STYLE),
            self.argv("set-option", "-wg", "window-status-style", "default"),
            self.argv("set-option", "-wg", "window-status-current-style", "default"),
        ]
        if self.panes:
            cmds += [
                self.argv("set-option", "-wg", "pane-border-status", "top"),
                self.argv("set-option", "-wg", "pane-border-format", PANE_BORDER_FORMAT),
                self.argv("set-option", "-wg", "pane-border-style", PANE_BORDER_STYLE),
                self.argv("set-option", "-wg", "pane-active-border-style", PANE_BORDER_STYLE),
            ]
            cmds += [self.argv("set-option", "-p", "-t", pane, PANE_NAME_OPTION, name)
                     for name, pane in self.panes.items()]
            cmds.append(self.argv("bind-key", "-n", TAB_CLICK_KEY, *self.tab_click_command()))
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

    def interrupt_command(self, ctl_interrupt):
        """Ask first; then `ctl interrupt`, expand the run window or pane, show INTERRUPT."""
        return confirm_command(INTERRUPT_PROMPT, [
            ("run-shell", "-b", self._quiet([ctl_interrupt])),
            self.expand_command(WINDOW_RUN), ("display-message", "INTERRUPT")])

    def menu_flags(self, settings, ctl):
        """Flags that let `ctl menu` rebuild the same menu (host-only, internal)."""
        return (help_flags(settings) + ["--label", settings["label"]]
                + ["--menu-items", ",".join(settings["menu_items"])]
                + ["--shell", settings["shell"]]
                + switch_flags(settings) + self.tmux_flags() + ["--ctl-cmd", shlex.join(ctl)])

    def menu_command(self, settings, ctl, state=None):
        """The `display-menu` argv for the entries in `menu_items`.

        `state` maps entry names to on/off for the check marks. The shell
        entry shows only with shell = on and zoom only in split, running the
        commands of their keys; an entry's letter is `menu_letter`. The other
        actions run through `run-shell`; switches rebuild the menu afterwards so it
        reopens with the new state. tmux expands the menu commands as formats
        (and `run-shell` its command once more), so commands carrying the
        label or setting values are escaped for each expansion.
        """
        state = state or {}

        def sh(*extra):
            return shlex.join(list(ctl) + list(extra))
        launch = switch_flags(settings)
        reopen = sh("menu", *self.menu_flags(settings, ctl))

        def switch(*cmd):
            quiet = format_literal(self._quiet([sh(*cmd), reopen]))
            return format_literal("run-shell -b " + shlex.quote(quiet))
        hold = [("run-shell", "-b", self._quiet([sh("hold", *self.tmux_flags())])),
                self.expand_command(WINDOW_RUN)]
        goto = sh("goto", *self.tmux_flags())
        commands = {
            "hold": _chain(hold, quoted=True),
            "goto": shlex.join(["run-shell", "-b", self._quiet([goto])]),
            "hold_all": switch("sticky", "toggle"),
            "auto_start": switch("set", "auto_start", "toggle", *launch),
            "auto_end": switch("set", "auto_end", "toggle", *launch),
            "auto_reopen": switch("set", "auto_reopen", "toggle", *launch),
            "focus": switch("set", "focus", "toggle", *launch, *self.tmux_flags()),
            "lock": switch("set", "lock", "toggle", *self.tmux_flags()),
            "settings": format_literal(shlex.join(settings_popup(ctl, settings))),
            "help": format_literal(_chain(help_popup(ctl, settings), quoted=True)),
            "quit": format_literal(shlex.join(quit_command(self, settings["label"]))),
        }
        if step_interrupt_available():
            commands["interrupt"] = shlex.join(self.interrupt_command(sh("interrupt")))
        if settings["shell"] == "on":
            commands["shell"] = format_literal(shlex.join(self.shell_command()))
        if self.panes:
            commands["zoom"] = shlex.join(ZOOM_COMMAND)
        menu = ["display-menu", "-T", format_literal(settings["label"])]
        for name in (n for n in settings["menu_items"] if n in commands):
            label, why = MENU_TEXT[name]
            if name == "auto_end":
                why %= size_limit(settings["auto_end_bytes"] or DEFAULT_AUTO_END_BYTES)
            mark = CHECK_MARK if state.get(name) else NO_MARK
            menu += ["%s%s - %s" % (mark, label, why), menu_letter(settings, name),
                     commands[name]]
        return self.argv(*menu)

    def ui_commands(self, settings, ctl):
        """Status line and global key bindings; `ctl` is the argv prefix of `run-pi ctl`."""
        def sh(*extra):
            return shlex.join(list(ctl) + list(extra))
        hold = [("run-shell", "-b", self._quiet([sh("hold", *self.tmux_flags())])),
                self.expand_command(WINDOW_RUN)]
        cmds = [
            self.argv("set-option", "status-interval", "1"),
            self.argv("set-option", "status-right-length", "200"),
            self.argv("set-option", "status-right",
                      (PANE_WAITING_CARDS if self.panes else WAITING_CARDS)
                      + status_format(settings, sh("status", *status_flags(settings)),
                                      bool(self.panes),
                                      display_width(self.status_left(settings)))),
        ]
        if settings["prefix"]:
            cmds.append(self.argv("set-option", "prefix", settings["prefix"]))
        if settings["focus"] == "manual":
            cmds.append(self.argv("set-option", "-t", self.name, MANUAL_OPTION, "1"))
        actions = {"hold": _chain(hold, bound=True),
                   "goto": ["run-shell", "-b", self._quiet([sh("goto", *self.tmux_flags())])],
                   "lock": ["run-shell", "-b",
                            self._quiet([sh("set", "lock", "toggle", *self.tmux_flags())])],
                   "help": _chain(help_popup(ctl, settings), bound=True),
                   "menu": ["run-shell", "-b", format_literal(
                       self._quiet([sh("menu", *self.menu_flags(settings, ctl))]))],
                   "quit": quit_command(self, settings["label"])}
        if step_interrupt_available():
            actions["interrupt"] = self.interrupt_command(sh("interrupt"))
        if settings["shell"] == "on":
            actions["shell"] = list(self.shell_command())
            cmds += self.shell_exit_commands()
        if self.panes:
            actions["zoom"] = list(ZOOM_COMMAND)
        for action, key_name, chord_name in active_bindings(settings, bool(self.panes)):
            if settings[key_name]:
                cmds.append(self.argv("bind-key", settings[key_name], *actions[action]))
            if settings[chord_name]:
                cmds.append(self.argv("bind-key", "-n", settings[chord_name],
                                      *actions[action]))
        return cmds

    def attach(self):
        return self.argv("attach-session", "-t", self.name)

    def batch(self, commands):
        """One argv running `commands` (argv lists of this server) in order.

        tmux runs the `;`-separated commands one after another and stops at
        the first failing one, exiting non-zero with its error.
        """
        prefix = self.argv()
        if not commands or any(c[:len(prefix)] != prefix for c in commands):
            raise ValueError("batch needs argv lists of %s" % self.name)
        return self.argv(*_chain([c[len(prefix):] for c in commands]))

    def batches(self, commands, limit=BATCH_BYTES):
        """`batch` argvs covering `commands` in order, each within `limit` argv bytes.

        A single command above `limit` still gets an invocation of its own.
        """
        groups, size = [], 0
        for command in commands:
            cost = sum(len(a.encode("utf-8")) + 1 for a in command) + 2
            if not groups or size + cost > limit:
                groups.append([])
                size = 0
            groups[-1].append(command)
            size += cost
        return [self.batch(group) for group in groups]

    def execute(self, argv, env):
        try:
            proc = subprocess.run(argv, env=env, capture_output=True, text=True)
        except OSError:
            raise TmuxError("cannot execute %s" % self.binary)
        if proc.returncode != 0:
            line = (proc.stderr.strip().splitlines() or ["failed"])[0][:200]
            raise TmuxError("tmux: %s" % line)
        return proc.stdout

    def _window(self, window):
        return "%s:%s" % (self.name, window)

    def _target(self, window):
        """tmux target of `agent` or `run`: the pane id in split, else the window."""
        return self.panes[window] if self.panes else self._window(window)

    def tmux_flags(self):
        """`--tmux BIN` plus the pane ids, so ctl targets the same panes."""
        return ["--tmux", self.binary] + pane_flags(self.panes)

    def expand_command(self, window):
        """Expand the `agent` or `run` tab in its place and select it; select-window in tabs.

        In split agent owns the left place and run the right one, both
        expanded, so expanding only moves the focus. While the window is zoomed
        the zoomed view is the one place shown; `-Z` keeps the zoom, so a
        collapsed tab takes that place and the tab that held it collapses.
        While the shell is open (right place) agent and run share the left
        place: a tab held in the holding window swaps with the other one.
        """
        if not self.panes:
            return ("select-window", "-t", self._window(window))
        target = self.panes[window]
        zoom = ["select-pane", "-Z", "-t", target]
        if WINDOW_SHELL not in self.panes:
            return tuple(zoom)
        other = WINDOW_RUN if window == WINDOW_PI else WINDOW_PI
        held = _chain([self._swap(window, other), ["select-pane", "-t", target]], quoted=True)
        return ("if-shell", "-F", "-t", target, HELD_CONDITION, held, shlex.join(zoom))

    def front_command(self, window):
        """goto and broker focus: `expand_command`, then leave copy mode in the target.

        A target in copy mode shows old history; `send-keys -X cancel` returns
        it to the bottom, so its newest output is visible.
        """
        return tuple(_chain(self._front_parts(window)))

    def _front_parts(self, window):
        """The commands of `front_command`, to chain as argv or as one command string."""
        return [self.expand_command(window), self._leave_copy(self._target(window))]

    def _front_text(self, window):
        """`front_command(window)` as one command string."""
        return _chain(self._front_parts(window), quoted=True)

    @staticmethod
    def _leave_copy(target):
        """Leave copy mode in `target` so its newest output shows."""
        return _if(target, COPY_MODE_CONDITION,
                   shlex.join(["send-keys", "-t", target, "-X", "cancel"]))

    def auto_command(self, window):
        """Broker focus on `window` (a waiting card, a step, a reply) unless the shell is in full view.

        In tabs nothing moves while the shell window is current. In split
        without an open shell, or zoomed on agent or run, it is
        `front_command`. With the shell open and the window zoomed on it
        nothing moves; not zoomed, only the left place switches (a held target
        swaps in, the active position stays), so the shell keeps the keyboard
        focus. tmux checks the view when the command runs.
        """
        if not self.panes:
            return _if(self._session_target(), NOT_SHELL_WINDOW_CONDITION,
                       self._front_text(window))
        if WINDOW_SHELL not in self.panes:
            return self.front_command(window)
        shell, target = self.panes[WINDOW_SHELL], self.panes[window]
        other = WINDOW_RUN if window == WINDOW_PI else WINDOW_PI
        swap = _chain([_if(target, HELD_CONDITION, shlex.join(self._swap(window, other))),
                       self._leave_copy(target)], quoted=True)
        zoomed = shlex.join(_if(shell, INACTIVE_CONDITION, self._front_text(window)))
        return _if(shell, HELD_CONDITION, self._front_text(window),
                   shlex.join(_if(shell, NOT_ZOOMED_CONDITION, swap, zoomed)))

    def step_command(self, fronted):
        """Broker focus on `running`: run in front wherever it shares a place with agent.

        With both panes shown (split, shell hidden, not zoomed) the agent gets
        back the focus a waiting card took (`fronted`), and an auto-confirmed
        step moves nothing. Elsewhere (tabs, a zoomed window, an open shell)
        it is `auto_command("run")`, auto-confirmed steps included. tmux checks
        the view when the command runs.
        """
        collapsed = self.auto_command(WINDOW_RUN)
        if not self.panes:
            return collapsed
        run = self.panes[WINDOW_RUN]
        if fronted:
            split = _if(run, NOT_ZOOMED_CONDITION, self._front_text(WINDOW_PI),
                        shlex.join(collapsed))
        else:
            split = _if(run, ZOOMED_CONDITION, shlex.join(collapsed))
        if WINDOW_SHELL not in self.panes:
            return split
        return _if(self.panes[WINDOW_SHELL], HELD_CONDITION, shlex.join(split),
                   shlex.join(collapsed))

    def end_command(self):
        """Broker focus when the `run` call returns: agent in front where run held the shared place.

        Tabs: only from the run window. Split zoomed on run: agent takes the
        zoomed view. Shell open: while run holds the left place, agent swaps
        in through `auto_command`, so the shell keeps the keyboard focus and a
        shell in full view stays. Both panes shown, or agent already in
        front: nothing moves. tmux checks the view when the command runs.
        """
        if not self.panes:
            return _if(self._session_target(), RUN_WINDOW_CONDITION,
                       self._front_text(WINDOW_PI))
        run = self.panes[WINDOW_RUN]
        zoomed = _if(run, SHOWN_ALONE_CONDITION, self._front_text(WINDOW_PI))
        if WINDOW_SHELL not in self.panes:
            return zoomed
        opened = _if(run, NOT_HELD_CONDITION, shlex.join(self.auto_command(WINDOW_PI)))
        return _if(self.panes[WINDOW_SHELL], HELD_CONDITION, shlex.join(zoomed),
                   shlex.join(opened))

    def _session_target(self):
        """Target of the current window (its active pane) of this session."""
        return "%s:" % self.name

    def _swap(self, source, target):
        """Swap two named panes keeping the active position (`-d`)."""
        return ["swap-pane", "-d", "-s", self.panes[source], "-t", self.panes[target]]

    def shell_command(self):
        """Shell key: open the shell with the focus, or hide it again.

        In tabs it selects the shell window (its tab shows while it is current)
        and from the shell window leaves it. In split opening swaps the held
        shell into the right place (run goes to the holding window) and
        selects it; hiding swaps the held pane back so agent is left and run
        right again. Hiding gives the focus to the side in front without the
        shell (`_shell_follow`). The shell process keeps running either way;
        once it has exited, opening starts a new one in its pane first.
        """
        if not self.panes:
            shell = self._window(WINDOW_SHELL)
            select = _chain([self._respawn_dead(), ["select-window", "-t", shell]], quoted=True)
            return ("if-shell", "-F", SHELL_WINDOW_CONDITION, self._shell_follow(), select)
        shell = self.panes[WINDOW_SHELL]
        expand = _chain([self._respawn_dead(), self._swap(WINDOW_SHELL, WINDOW_RUN),
                         ["select-pane", "-t", shell]], quoted=True)
        return ("if-shell", "-F", "-t", shell, HELD_CONDITION, expand, self._shell_collapse())

    def _respawn_dead(self):
        """Start the shell command again in its pane (same id, start directory) once it exited."""
        target = self._target(WINDOW_SHELL)
        return _if(target, DEAD_CONDITION, shlex.join(["respawn-pane", "-t", target]))

    def shell_exit_command(self):
        """Shell process exit: hide the open shell as the shell key does, else nothing.

        The `pane-died` hook of the shell pane runs it. In tabs it leaves the
        shell window while that is current; in split it collapses the shell
        when it is not held, so agent is left and run right again.
        """
        if not self.panes:
            return _if(self._session_target(), SHELL_WINDOW_CONDITION, self._shell_follow())
        return _if(self.panes[WINDOW_SHELL], NOT_HELD_CONDITION, self._shell_collapse())

    def shell_exit_commands(self):
        """Keep the shell pane once its process exits and hide it then (`shell_exit_command`)."""
        target = self._target(WINDOW_SHELL)
        return [self.argv("set-option", "-p", "-t", target, "remain-on-exit", "on"),
                self.argv("set-hook", "-p", "-t", target, "pane-died",
                          shlex.join(self.shell_exit_command()))]

    def shell_click_command(self):
        """Split shell tab click: give the open shell pane the focus, never hide it.

        The tab is drawn only while the shell is open; `select-pane -Z` keeps a
        zoom and gives the shell the zoomed view, and an active shell stays as it is.
        """
        return ("select-pane", "-Z", "-t", self.panes[WINDOW_SHELL])

    def _shell_collapse(self):
        """Hide the shell: swap the held pane back so agent is left and run right again."""
        collapse = [
            "if-shell", "-F", "-t", self.panes[WINDOW_RUN], HELD_CONDITION,
            shlex.join(self._swap(WINDOW_RUN, WINDOW_SHELL)),
            _chain([self._swap(WINDOW_PI, WINDOW_SHELL), self._swap(WINDOW_PI, WINDOW_RUN)],
                   quoted=True)]
        return _chain([collapse, shlex.split(self._shell_follow())], quoted=True)

    def _shell_follow(self):
        """Focus after hiding the shell: the side in front without it, while focus follows.

        With focus = auto and the lock off (`FOLLOW_CONDITION`) run gets the
        focus while its state is confirm or running, else agent. Otherwise
        tabs return to the last window and split keeps the active position
        of the swap.
        """
        if self.panes:
            run, select = self.panes[WINDOW_RUN], ["select-pane", "-Z", "-t"]
            sides = (self.panes[WINDOW_RUN], self.panes[WINDOW_PI])
            other = None
        else:
            run, select = self._window(WINDOW_RUN), ["select-window", "-t"]
            sides = (self._window(WINDOW_RUN), self._window(WINDOW_PI))
            other = shlex.join(["last-window", "-t", self.name])
        pick = _if(run, RUN_ACTIVE_CONDITION, *(shlex.join(select + [s]) for s in sides))
        return shlex.join(_if(run, FOLLOW_CONDITION, shlex.join(pick), other))

    def tab_click_command(self):
        """Status-line click in split: expand the tab of the clicked user range.

        The shell tab follows `shell_click_command`. Clicks outside a tab range
        keep the tmux default (select the window).
        """
        tabs = [(w, self.expand_command(w)) for w in (WINDOW_RUN, WINDOW_PI)]
        if WINDOW_SHELL in self.panes:
            tabs.append((WINDOW_SHELL, self.shell_click_command()))
        command = ["select-window", "-t", "="]
        for window, action in tabs:
            command = ["if-shell", "-F", TAB_RANGE_CONDITION % window,
                       shlex.join(action), shlex.join(command)]
        return command

    def set_state(self, window, state):
        """Write the state option the tab (or pane border) formats read; empty clears it."""
        target = self._target(window)
        scope = "-p" if self.panes else "-w"
        args = [scope, "-t", target, STATE_OPTION, state] if state else \
            [scope, "-u", "-t", target, STATE_OPTION]
        try:
            subprocess.run(self.argv("set-option", *args), capture_output=True)
        except OSError:
            pass

    def mark_lock(self, on):
        """Set (or clear) the session lock option the lock icon follows the front tab by."""
        args = ["-t", self.name, LOCK_OPTION, "1"] if on else ["-u", "-t", self.name, LOCK_OPTION]
        self.execute(self.argv("set-option", *args), None)

    def mark_manual(self, on):
        """Set (or clear) the session option the shell key reads focus = manual by."""
        self._mark(MANUAL_OPTION, on)

    def mark_pause(self, on):
        """Set (or clear) the session pause option the hint highlights `pause` by."""
        self._mark(PAUSE_OPTION, on)

    def mark_menu(self, on):
        """Set (or clear) the session menu option the hint highlights `menu` by."""
        self._mark(MENU_OPTION, on)

    def _mark(self, option, on):
        """Set (or clear) a session hint option; display only, a failure is ignored."""
        args = ["-t", self.name, option, "1"] if on else ["-u", "-t", self.name, option]
        try:
            subprocess.run(self.argv("set-option", *args), capture_output=True)
        except OSError:
            pass

    def ring(self, window):
        """Ring the tmux bell on a window by writing BEL to its pane tty."""
        try:
            proc = subprocess.run(
                self.argv("display-message", "-p", "-t", self._target(window), "#{pane_tty}"),
                capture_output=True, text=True)
            tty = proc.stdout.strip()
            if proc.returncode == 0 and tty.startswith("/dev/"):
                with open(tty, "wb", buffering=0) as handle:
                    handle.write(b"\a")
        except OSError:
            pass

    def goto(self):
        """Select the window (pane in split) that needs attention; return its name or None."""
        if self.panes:
            listing = ("list-panes", "-s", "-t", self.name, "-F",
                       "#{%s}\t#{%s}" % (PANE_NAME_OPTION, STATE_OPTION))
        else:
            listing = ("list-windows", "-t", self.name, "-F",
                       "#{window_name}\t#{%s}" % STATE_OPTION)
        try:
            proc = subprocess.run(self.argv(*listing), capture_output=True, text=True)
        except OSError:
            raise TmuxError("cannot execute %s" % self.binary)
        if proc.returncode != 0:
            raise TmuxError("tmux: %s" % ((proc.stderr.strip().splitlines() or ["failed"])[0][:200]))
        rows = [l.partition("\t")[::2] for l in proc.stdout.splitlines()]
        window = pick_attention(r for r in rows if not self.panes or r[0] in self.panes)
        if window:
            self.execute(self.argv(*self.front_command(window)), None)
        return window

    def select(self, window):
        """Broker focus on a waiting card or a reply (`auto_command`); failures are ignored."""
        self._display(self.auto_command(window))

    def step_focus(self, fronted):
        """Broker focus when a step runs (`step_command`); failures are ignored."""
        self._display(self.step_command(fronted))

    def end_focus(self):
        """Broker focus when the `run` call returns (`end_command`); failures are ignored."""
        self._display(self.end_command())

    def _display(self, command):
        """Run a display-only tmux command; failures are ignored."""
        try:
            subprocess.run(self.argv(*command), capture_output=True)
        except OSError:
            pass
