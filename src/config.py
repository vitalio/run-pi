"""Config file loading, value validation, and flag/config/default merging."""
import configparser
import os
import re
import stat
import unicodedata

from textdoc import doc_heading, doc_row, doc_text, plain_text  # build: local

SECTION = "default"
# Entries of the interactive tmux menu, in menu order.
MENU_ITEMS = ("hold", "goto", "interrupt", "hold_all", "auto_start", "auto_end",
              "auto_reopen", "focus", "lock", "shell", "zoom", "settings", "help", "quit")
# Byte limit used when the menu switches auto-end on and auto_end_bytes is 0.
DEFAULT_AUTO_END_BYTES = 20000
# Window layouts: tabs (two windows), split (two panes), auto (split when wide).
LAYOUTS = ("tabs", "split", "auto")
FOCUS_MODES = ("manual", "auto")
THINKING_LEVELS = ("off", "minimal", "low", "medium", "high", "xhigh")
# Name shown in the session (status line, menu, prompts) unless `label` is set.
DEFAULT_LABEL = "run-pi"
# Longest accepted `label`, in characters; a longer one is an error, never cut.
LABEL_MAX_CHARS = 32
# Largest accepted `help_file`, in bytes; a larger file is an error, never cut.
HELP_FILE_MAX_BYTES = 65536
_CATEGORY_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


class ConfigError(Exception):
    """Invalid configuration, flag value, or environment input."""


def _text(key, raw):
    value = raw.strip()
    if not value or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ConfigError("invalid value for '%s': expected non-empty text" % key)
    return value


def _choice(choices):
    def parse(key, raw):
        value = raw.strip()
        if value not in choices:
            raise ConfigError("invalid value for '%s': %r (expected one of: %s)"
                              % (key, value, ", ".join(choices)))
        return value
    return parse


def _int(minimum, maximum=None):
    def parse(key, raw):
        value = raw.strip()
        number = int(value) if value.isascii() and value.isdigit() else None
        if number is None or number < minimum or maximum is not None and number > maximum:
            expected = ("integer %d-%d" % (minimum, maximum) if maximum is not None
                        else "integer >= %d" % minimum)
            raise ConfigError("invalid value for '%s': %r (expected %s)" % (key, value, expected))
        return number
    return parse


def _items(raw):
    return [p.strip() for p in re.split(r"[,\n]", raw) if p.strip()]


def _extensions(key, raw):
    items = _items(raw)
    if any(ord(c) < 32 for item in items for c in item):
        raise ConfigError("invalid value for '%s': control character in path" % key)
    return items


def _categories(key, raw):
    items = _items(raw)
    for item in items:
        if not _CATEGORY_RE.match(item):
            raise ConfigError("invalid value for '%s': bad category %r "
                              "(expected lowercase letters, digits, '-')" % (key, item))
    return items


def _tmux_key(key, raw):
    value = raw.strip()
    if value.lower() == "none":
        return None
    if not _KEY_RE.match(value):
        raise ConfigError("invalid value for '%s': %r (expected tmux key name "
                          "or 'none')" % (key, value))
    return value


def _menu_items(key, raw):
    items = _items(raw)
    bad = [i for i in items if i not in MENU_ITEMS]
    if bad or not items:
        raise ConfigError("invalid value for '%s': %s (expected a comma list of: %s)"
                          % (key, repr(bad[0]) if bad else "empty list", ", ".join(MENU_ITEMS)))
    return list(dict.fromkeys(items))


def _label(key, raw):
    """Displayed name: non-empty, one line, no control characters, bounded length."""
    value = raw.strip()
    if not value:
        raise ConfigError("invalid value for '%s': expected non-empty text" % key)
    if any(unicodedata.category(c) in ("Cc", "Zl", "Zp") for c in value):
        raise ConfigError("invalid value for '%s': control characters and line breaks "
                          "are not allowed" % key)
    if len(value) > LABEL_MAX_CHARS:
        raise ConfigError("invalid value for '%s': %d characters (at most %d)"
                          % (key, len(value), LABEL_MAX_CHARS))
    return value


def _file_path(key, raw):
    """A file path without control characters, made absolute (popups run elsewhere)."""
    value = _text(key, raw)
    return os.path.abspath(os.path.expanduser(value))


def read_help_file(path):
    """Text of the caller help file; ConfigError naming `path` when it is unusable.

    The file must be a readable regular file of at most HELP_FILE_MAX_BYTES
    bytes of UTF-8 text.
    """
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            raise ConfigError("help file %s: not a regular file" % path)
        with open(path, "rb") as handle:
            data = handle.read(HELP_FILE_MAX_BYTES + 1)
    except OSError as exc:
        raise ConfigError("help file %s: cannot read: %s" % (path, exc.strerror or exc))
    if len(data) > HELP_FILE_MAX_BYTES:
        raise ConfigError("help file %s: larger than %d bytes" % (path, HELP_FILE_MAX_BYTES))
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise ConfigError("help file %s: not valid UTF-8" % path)


def _thinking(key, raw):
    return _choice(THINKING_LEVELS)(key, raw)


# key -> (default, parser); order is the documented order.
SCHEMA = {
    "model": (None, _text),
    "thinking": (None, _thinking),
    "extensions": ([], _extensions),
    "auto_start": ("off", _choice(("off", "clean"))),
    "auto_allow": ([], _categories),
    "auto_end_bytes": (0, _int(0)),
    "auto_reopen": ("on", _choice(("off", "on"))),
    "auto_max_steps": (0, _int(0)),
    "large_output_bytes": (100000, _int(1)),
    "card_frame": ("full", _choice(("open", "full"))),
    "tool_result_max_bytes": (524288, _int(1)),
    "menu_items": (list(MENU_ITEMS), _menu_items),
    "label": (DEFAULT_LABEL, _label),
    "help_file": (None, _file_path),
    "mouse": ("on", _choice(("on", "off"))),
    "focus": ("auto", _choice(FOCUS_MODES)),
    "layout": ("auto", _choice(LAYOUTS)),
    "split_ratio": (50, _int(10, 90)),
    "split_min_cols": (160, _int(1)),
    "shell": ("on", _choice(("off", "on"))),
    "bell_confirm": ("off", _choice(("on", "off"))),
    "bell_reply": ("off", _choice(("on", "off"))),
    "prefix": ("C-b", _tmux_key),
    "hold_key": ("p", _tmux_key),
    "goto_key": ("g", _tmux_key),
    "help_key": ("h", _tmux_key),
    "menu_key": ("m", _tmux_key),
    "quit_key": ("q", _tmux_key),
    "shell_key": ("s", _tmux_key),
    "interrupt_key": ("i", _tmux_key),
    "zoom_key": ("z", _tmux_key),
    "lock_key": ("l", _tmux_key),
    "hold_chord": (None, _tmux_key),
    "goto_chord": (None, _tmux_key),
    "help_chord": (None, _tmux_key),
    "menu_chord": (None, _tmux_key),
    "quit_chord": (None, _tmux_key),
    "shell_chord": (None, _tmux_key),
    "interrupt_chord": (None, _tmux_key),
    "zoom_chord": (None, _tmux_key),
    "lock_chord": (None, _tmux_key),
}
KEY_NAMES = ("prefix", "hold_key", "goto_key", "help_key", "menu_key", "quit_key",
             "shell_key", "interrupt_key", "zoom_key", "lock_key", "hold_chord",
             "goto_chord", "help_chord", "menu_chord", "quit_chord", "shell_chord",
             "interrupt_chord", "zoom_chord", "lock_chord")
# Keys bound in the prefix table and root-table chords, as (action, key, chord).
BINDINGS = (("hold", "hold_key", "hold_chord"), ("goto", "goto_key", "goto_chord"),
            ("interrupt", "interrupt_key", "interrupt_chord"),
            ("lock", "lock_key", "lock_chord"),
            ("help", "help_key", "help_chord"),
            ("menu", "menu_key", "menu_chord"),
            ("quit", "quit_key", "quit_chord"),
            ("shell", "shell_key", "shell_chord"),
            ("zoom", "zoom_key", "zoom_chord"))


def _reject_duplicates(settings, names):
    seen = {}
    for name in names:
        value = settings[name]
        if value is None:
            continue
        if value in seen:
            raise ConfigError("%s and %s must differ: %r" % (seen[value], name, value))
        seen[value] = name


def defaults():
    """Return a fresh dict of built-in defaults."""
    return {k: (list(d) if isinstance(d, list) else d) for k, (d, _) in SCHEMA.items()}


def parse_value(key, raw):
    """Validate one raw string for a config key and return the typed value."""
    if key not in SCHEMA:
        raise ConfigError("unknown key '%s'" % key)
    return SCHEMA[key][1](key, raw)


def config_path(env):
    """Return (path, explicit); explicit is True when RUN_PI_CONFIG is set."""
    custom = env.get("RUN_PI_CONFIG")
    if custom:
        return custom, True
    return os.path.join(os.path.expanduser("~"), ".config", "run-pi", "config"), False


def state_dir(env):
    custom = env.get("RUN_PI_STATE_DIR")
    if custom:
        return custom
    return os.path.join(os.path.expanduser("~"), ".local", "state", "run-pi")


def load_file(path):
    """Parse a config file into typed values for the keys it sets."""
    parser = configparser.ConfigParser(
        interpolation=None, inline_comment_prefixes=(";",),
        default_section="\0unused")
    parser.optionxform = str
    try:
        with open(path, encoding="utf-8") as handle:
            parser.read_file(handle)
    except OSError as exc:
        raise ConfigError("%s: cannot read: %s" % (path, exc.strerror or exc))
    except UnicodeDecodeError:
        raise ConfigError("%s: not valid UTF-8" % path)
    except configparser.Error as exc:
        raise ConfigError("%s: %s" % (path, " ".join(str(exc).split())))
    for name in parser.sections():
        if name != SECTION:
            raise ConfigError("%s: unknown section [%s] (only [%s] is supported)"
                              % (path, name, SECTION))
    values = {}
    if parser.has_section(SECTION):
        for key, raw in parser.items(SECTION):
            try:
                values[key] = parse_value(key, raw)
            except ConfigError as exc:
                raise ConfigError("%s: %s" % (path, exc))
    return values


def load_settings(env, flags):
    """Merge built-in defaults, the config file, and parsed flag values.

    `flags` maps config keys to raw strings (None when the flag is absent).
    Precedence: flag > config file > built-in default. `settings["sources"]`
    maps every config key to "flag", "config" or "default", and
    "config_path" to "RUN_PI_CONFIG" or "default".
    """
    settings = defaults()
    sources = dict.fromkeys(SCHEMA, "default")
    path, explicit = config_path(env)
    if explicit or os.path.exists(path):
        values = load_file(path)
        settings.update(values)
        sources.update(dict.fromkeys(values, "config"))
    for key, raw in flags.items():
        if raw is not None:
            settings[key] = parse_value(key, raw)
            sources[key] = "flag"
    _reject_duplicates(settings, [b[1] for b in BINDINGS])
    _reject_duplicates(settings, [b[2] for b in BINDINGS])
    sources["config_path"] = "RUN_PI_CONFIG" if explicit else "default"
    settings["config_path"] = path
    settings["state_dir"] = state_dir(env)
    settings["sources"] = sources
    return settings


def raw_value(value):
    """A typed setting as raw config text: lists comma-joined, None as `none`."""
    if value is None:
        return "none"
    if isinstance(value, list):
        return ",".join(value)
    return str(value)


def settings_report(settings, live=None):
    """Plain text of `settings_doc`."""
    return plain_text(settings_doc(settings, live))


def settings_doc(settings, live=None):
    """The config file path, then every config key with its source and value.

    `live` (the settings with per-session overrides applied) shows values the
    menu changed for the running session with the source "session". Only
    config keys are printed, so tokens and environment values never appear.
    """
    sources, path = settings["sources"], settings["config_path"]
    where = ("from RUN_PI_CONFIG" if sources["config_path"] == "RUN_PI_CONFIG"
             else "default location")
    if not os.path.exists(path):
        where += ", not found"
    width = max(map(len, SCHEMA)) + 2
    doc = [doc_heading("config file: %s (%s)" % (path, where)), doc_text(),
           doc_heading("KEY".ljust(width) + "SOURCE".ljust(9) + "VALUE")]
    for key in SCHEMA:
        value, source = settings[key], sources[key]
        if live is not None and live[key] != value:
            value, source = live[key], "session"
        doc.append(doc_row(key.ljust(width) + source.ljust(9) + (raw_value(value) or "none"),
                           key))
    return doc
