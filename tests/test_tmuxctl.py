import contextlib
import json
import os
import io
import pty
import re
import shlex
import subprocess
import unicodedata
import unittest

import ctl
import helpers
import tmuxctl
from config import DEFAULT_AUTO_END_BYTES, defaults


class LabelTextTest(unittest.TestCase):
    CTL = ["run-pi", "ctl", "-s", "S1"]

    def menu(self, **over):
        return tmuxctl.Tmux("S1").menu_command(dict(defaults(), **over), self.CTL)

    def test_menu_title_and_quit_prompt_default_to_run_pi(self):
        argv = self.menu()
        self.assertEqual(argv[1:6], ["-L", "run-pi-S1", "display-menu", "-T", "run-pi"])
        self.assertEqual(shlex.split(argv[-1])[:3],
                         ["confirm-before", "-p", "Quit run-pi and stop the agent? (y/n)"])

    def test_menu_escapes_the_label_once_per_format_expansion(self):
        argv = self.menu(label="a#b 5%")
        self.assertEqual(argv[5], "a##b 5%")
        quit_ = shlex.split(argv[-1].replace("##", "#"))
        self.assertEqual(quit_[:3],
                         ["confirm-before", "-p", "Quit a##b 5%% and stop the agent? (y/n)"])
        switches = [c for c in argv
                    if c.startswith("run-shell -b ") and "set auto_start toggle" in c]
        self.assertEqual(len(switches), 1)
        shell = shlex.split(switches[0].replace("##", "#"))[2].replace("##", "#")
        self.assertEqual(shell.count("--label 'a#b 5%'"), 1)

    def test_exit_message_names_the_label(self):
        for label in ("run-pi", "my 'agent' 5%"):
            with self.subTest(label=label):
                text = tmuxctl.Tmux("S1", binary="true").pane_shell(["sh", "-c", "exit 3"], label)
                proc = subprocess.run(["sh", "-c", text], input="\n", capture_output=True,
                                      text=True)
                self.assertEqual(proc.stdout, "%s: exited with status 3; press Enter\n" % label,
                                 msg=proc.stderr)
        first = tmuxctl.Tmux("S1").start_commands(["r"], ["s"], "/w", label="X")[0]
        self.assertEqual(first[-1].count("press Enter\\n' X $rc"), 1)

    def test_run_pane_keeps_failed_broker_output(self):
        tmux = tmuxctl.Tmux("S1", binary="true")
        for code, out in ((0, "boom\n"),
                          (3, "boom\nmy 'agent' run: exited with status 3; press Enter\n")):
            with self.subTest(code=code):
                text = tmux.run_shell(["sh", "-c", "echo boom; exit %d" % code], "my 'agent'")
                proc = subprocess.run(["sh", "-c", text + "; echo closed"], input="\n",
                                      capture_output=True, text=True)
                self.assertEqual(proc.stdout, out + "closed\n", msg=proc.stderr)
        # Without Enter the failed pane waits; read sees end of input here instead.
        text = tmux.run_shell(["sh", "-c", "exit 1"])
        proc = subprocess.run(["sh", "-c", text], input="", capture_output=True, text=True)
        self.assertEqual(proc.stdout, "run-pi run: exited with status 1; press Enter\n",
                         msg=proc.stderr)
        for ratio in (None, 70):
            with self.subTest(ratio=ratio):
                run = tmux.start_commands(["r"], ["s", "a b"], "/w", ratio, label="X")[1]
                self.assertEqual(run[-1], tmux.run_shell(["s", "a b"], "X"))

    def test_literal_helpers(self):
        self.assertEqual(tmuxctl.format_literal("a#{b}%c"), "a##{b}%c")
        self.assertEqual(tmuxctl.strftime_literal("a#{b}%c"), "a##{b}%%c")
        self.assertEqual(tmuxctl.display_width("caf\u00e9 \u65e5\u672c e\u0301"), 11)


class StepInterruptAvailabilityTest(unittest.TestCase):
    SETTINGS = dict(defaults(), shell="off", interrupt_key="i", interrupt_chord="F8",
                    menu_items=["interrupt", "quit"])

    def test_hint_and_menu_follow_the_capability(self):
        for available in (True, False):
            with self.subTest(available=available), helpers.interrupt_capability(available):
                hint = tmuxctl.key_hint(self.SETTINGS)
                menu = tmuxctl.Tmux("S1").menu_command(self.SETTINGS, ["run-pi", "ctl"])
                self.assertEqual(hint.count("interrupt"), 2 if available else 0)
                self.assertEqual(sum("Interrupt step" in a for a in menu), int(available))
                self.assertEqual(sum("Quit - " in a for a in menu), 1)
        with helpers.interrupt_capability(False):
            self.assertEqual(tmuxctl.key_hint(self.SETTINGS),
                             "Ctrl+b: pause goto lock help menu quit")


class HintLineTest(unittest.TestCase):
    def test_hint_line_keeps_detailed_settings(self):
        s = dict(defaults(), auto_start="clean", auto_reopen="on")
        self.assertIn("auto-start: clean | auto-end: off | auto-reopen: on",
                      tmuxctl.hint_line(s))
        self.assertNotIn("#[", tmuxctl.hint_line(s))

    def test_hint_line_shows_limit_only_when_set(self):
        self.assertNotIn("auto-max", tmuxctl.hint_line(defaults()))
        s = defaults()
        s["auto_max_steps"] = 7
        self.assertIn("auto-max: 7 steps", tmuxctl.hint_line(s))


class SizeLimitTest(unittest.TestCase):
    def test_size_limit_forms(self):
        cases = {0: "off", 50000: "<50KB", 1000: "<1KB", 1000000: "<1MB",
                 2000000: "<2MB", 1500000: "<1500KB", 1500: "<1500B", 1: "<1B"}
        for limit, text in cases.items():
            with self.subTest(limit=limit):
                self.assertEqual(tmuxctl.size_limit(limit), text)

    def test_elapsed_text_forms(self):
        cases = {0: "0:00", 5.9: "0:05", 65: "1:05", 3599: "59:59", 3600: "1:00:00",
                 36061: "10:01:01", -3: "0:00"}
        for seconds, text in cases.items():
            with self.subTest(seconds=seconds):
                self.assertEqual(tmuxctl.elapsed_text(seconds), text)

    def test_state_text_shows_compact_limit(self):
        s = defaults()
        self.assertIn("auto-end: off", tmuxctl.state_text(s))
        s["auto_end_bytes"] = DEFAULT_AUTO_END_BYTES
        self.assertIn("auto-end: <20KB |", tmuxctl.state_text(s))
        self.assertIn("auto-end: <20KB |", tmuxctl.hint_line(s))

    def test_menu_shows_compact_default_limit(self):
        why = tmuxctl.MENU_TEXT["auto_end"][1] % tmuxctl.size_limit(DEFAULT_AUTO_END_BYTES)
        self.assertTrue(why.endswith("is <20KB"))


class AttentionTest(helpers.TmpDirCase):
    def calls(self):
        with open(os.path.join(self.tmp, "tmux.log")) as handle:
            return [json.loads(line) for line in handle]

    def test_pick_attention_prefers_confirm_over_reply(self):
        pick = tmuxctl.pick_attention
        self.assertEqual(pick([("agent", "reply"), ("run", "confirm")]), "run")
        self.assertEqual(pick([("run", "confirm"), ("agent", "reply")]), "run")
        self.assertEqual(pick([("agent", "reply"), ("run", "running")]), "agent")
        self.assertIsNone(pick([("agent", ""), ("run", "running")]))
        self.assertIsNone(pick([]))

    def goto(self, windows):
        stub = helpers.make_stub_tmux(self.tmp, windows)
        return tmuxctl.Tmux("S1", stub).goto()

    def test_goto_selects_by_priority(self):
        self.assertEqual(self.goto("agent\treply\nrun\tconfirm\n"), "run")
        self.assertEqual(self.calls()[-1],
                         ["-L", "run-pi-S1", "select-window", "-t", "run-pi-S1:run", ";"]
                         + leave_copy("run-pi-S1:run"))

    def test_goto_without_waiting_window_does_nothing(self):
        self.assertIsNone(tmuxctl.pick_attention([("agent", "working"), ("run", "running")]))
        self.assertIsNone(self.goto("agent\tworking\nrun\trunning\n"))
        self.assertEqual([c[2] for c in self.calls()], ["list-windows"])

    def test_select_fronts_and_leaves_copy_mode_only_in_the_target(self):
        """Broker focus is `auto_command`: `front_command` in split, behind the shell check in tabs."""
        for panes in (None, {"agent": "%3", "run": "%4"}):
            for window in ("run", "agent"):
                with self.subTest(split=bool(panes), window=window):
                    log = os.path.join(self.tmp, "tmux.log")
                    if os.path.exists(log):
                        os.unlink(log)
                    tmux = tmuxctl.Tmux("S1", helpers.make_stub_tmux(self.tmp), panes)
                    tmux.select(window)
                    target = panes[window] if panes else "run-pi-S1:%s" % window
                    (call,) = self.calls()
                    self.assertEqual(call[2:], list(tmux.auto_command(window)))
                    front = call[2:] if panes else shlex.split(call[-1])
                    self.assertEqual(front, list(tmux.front_command(window)))
                    self.assertEqual(front[-len(leave_copy(target)):], leave_copy(target))

    def test_ctl_goto_command(self):
        stub = helpers.make_stub_tmux(self.tmp, "agent\treply\nrun\t\n")
        out = io.StringIO()
        self.assertEqual(ctl.ctl_main(["-s", "S1", "goto", "--tmux", stub], {}, out), 0)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(self.calls()[-1][2:], ["select-window", "-t", "run-pi-S1:agent", ";"]
                         + leave_copy("run-pi-S1:agent"))

    def test_set_state_writes_and_clears_window_option(self):
        tmux = tmuxctl.Tmux("S1", helpers.make_stub_tmux(self.tmp))
        tmux.set_state("run", "confirm")
        tmux.set_state("run", "")
        self.assertEqual([c[2:] for c in self.calls()], [
            ["set-option", "-w", "-t", "run-pi-S1:run", "@runpi_state", "confirm"],
            ["set-option", "-w", "-u", "-t", "run-pi-S1:run", "@runpi_state"]])

    def test_ring_writes_bell_to_the_pane_tty(self):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        stub = helpers.make_stub_tmux(self.tmp, tty=os.ttyname(slave))
        tmuxctl.Tmux("S1", stub).ring("agent")
        self.assertEqual(os.read(master, 8), b"\a")

    def test_ring_ignores_unknown_tty(self):
        tmuxctl.Tmux("S1", helpers.make_stub_tmux(self.tmp, tty="")).ring("agent")

    def test_tab_format_reads_the_state_option(self):
        self.assertIn("#{@runpi_state}", tmuxctl.TAB_FORMAT)
        self.assertIn("#{@runpi_state}", tmuxctl.WAITING_CARDS)
        self.assertEqual(tmuxctl.TAB_FORMAT.count(" \u2581 #W"), 1)
        self.assertEqual(tmuxctl.CURRENT_TAB_FORMAT.count(" " + tmuxctl.ICONS_FORMAT + "#W"), 1)

    def test_state_label_keeps_the_surrounding_style(self):
        for state in ("confirm", "reply", "working", "running"):
            with self.subTest(state=state):
                self.assertEqual(render_state(tmuxctl._state_label(), state), " [%s]" % state)
        self.assertEqual(render_state(tmuxctl._state_label(), ""), "")
        for name in ("STATE_STYLE", "WAITING_STATE_STYLE", "WORKING_STATE_STYLE"):
            with self.subTest(name=name):
                self.assertFalse(hasattr(tmuxctl, name))

    def test_tabs_and_pane_titles_draw_labels_in_their_style(self):
        tab = tmuxctl.TAB_FORMAT.replace("#{?%s," % tmuxctl.SHELL_WINDOW_CONDITION, "#{?0,")
        current = tmuxctl.CURRENT_TAB_FORMAT
        title = resolve_pane(tmuxctl.PANE_BORDER_FORMAT, {
            "held": False, "window_zoomed_flag": False, "pane_active": True})
        for state in ("confirm", "reply", "working", "running"):
            for name, text in (("tab", tab), ("current", current), ("title", title)):
                with self.subTest(state=state, text=name):
                    text = render_state(text.replace("#{?window_start_flag,", "#{?1,"), state)
                    self.assertEqual(text.count(" [%s] " % state), 1)
                    self.assertEqual(text.count("][%s]" % state), 0)
        for name in ("TAB_FORMAT", "CURRENT_TAB_FORMAT", "PANE_BORDER_FORMAT",
                     "SPLIT_TAB_FORMAT"):
            with self.subTest(name=name):
                self.assertEqual(getattr(tmuxctl, name).count(tmuxctl.DRACULA_YELLOW), 0)

    def test_status_line_card_shows_only_confirm(self):
        card = tmuxctl._waiting_card
        self.assertEqual(tmuxctl.CARD_STATES, ("confirm",))
        self.assertEqual(render_state(card("run"), "confirm"),
                         "#[%s] run: confirm #[default] " % tmuxctl.CARD_STYLE)
        for state in ("reply", "working", "running", ""):
            with self.subTest(state=state):
                self.assertEqual(render_state(card("agent"), state), "")
        for text, piece, want in (
                (tmuxctl.WAITING_CARDS, card("#W"), 2),
                (tmuxctl.PANE_WAITING_CARDS, card("#{@runpi_name}"), 4)):
            with self.subTest(piece=piece[-40:]):
                self.assertEqual(text.count(piece), want)
                self.assertEqual(text.count("[#{@runpi_state}]"), 0)

    def test_status_line_carries_no_state_text(self):
        self.assertFalse(hasattr(tmuxctl, "STATE_LINE"))
        self.assertFalse(hasattr(tmuxctl, "PANE_STATE_LINE"))
        panes = {"agent": "%1", "run": "%2"}
        for split, cards in ((False, tmuxctl.WAITING_CARDS), (True, tmuxctl.PANE_WAITING_CARDS)):
            with self.subTest(split=split):
                ui = tmuxctl.Tmux("S1", panes=panes if split else None).ui_commands(
                    dict(defaults(), shell="off"), ["ctl"])
                (right,) = [helpers.wide_status(c[-1]) for c in ui if "status-right" in c]
                self.assertTrue(right.startswith(cards + tmuxctl.PREFIX_NAME_MARK % "Ctrl+b"))
                for state in ("reply", "working", "running"):
                    text = right.replace("#{@runpi_name}", "run")
                    self.assertEqual(render_state(text, state).count(state), 0)
                self.assertEqual(render_state(right.replace("#{@runpi_name}", "run"),
                                              "confirm").count(": confirm #[default] "),
                                 4 if split else 2)

    def test_tabs_and_titles_share_the_state_label(self):
        label = tmuxctl._state_label()
        for name, text, want in (
                ("tab", tmuxctl.TAB_FORMAT, 1), ("current", tmuxctl.CURRENT_TAB_FORMAT, 1),
                ("title", tmuxctl.PANE_BORDER_FORMAT, 1),
                ("split", tmuxctl.SPLIT_TAB_FORMAT, 2 * len(tmuxctl.SPLIT_TABS) * 2)):
            with self.subTest(text=name):
                self.assertEqual(text.count(label), want)

    def test_lock_icon_is_one_cell_and_shared_by_tabs_and_titles(self):
        glyph = tmuxctl.LOCK_GLYPH
        self.assertEqual(tmuxctl.ICONS_FORMAT, "#{?#{&&:#{@runpi_lock},1},%s ,}" % glyph)
        self.assertEqual(len(glyph), 1)
        self.assertNotIn(unicodedata.east_asian_width(glyph), ("W", "F"))
        for name, text, want in (("TAB_FORMAT", tmuxctl.TAB_FORMAT, 0),
                                 ("CURRENT_TAB_FORMAT", tmuxctl.CURRENT_TAB_FORMAT, 1)):
            with self.subTest(name=name):
                self.assertEqual(text.count(glyph), want)
        self.assertEqual(tmuxctl.PANE_BORDER_FORMAT.count(tmuxctl.PANE_ICONS), 1)
        self.assertEqual(tmuxctl.SPLIT_TAB_FORMAT.count(tmuxctl.PANE_ICONS),
                         2 * len(tmuxctl.SPLIT_TABS) * 2)
        self.assertEqual(tmuxctl.SPLIT_TAB_FORMAT.count(glyph),
                         tmuxctl.SPLIT_TAB_FORMAT.count(tmuxctl.PANE_ICONS))

    def test_lock_icon_follows_the_front_window_or_pane(self):
        self.assertIn("#{@runpi_lock}", tmuxctl.PANE_ICONS)
        self.assertIn(tmuxctl.PANE_CURRENT, tmuxctl.PANE_ICONS)
        self.assertNotIn("window_active", tmuxctl.PANE_ICONS)
        self.assertNotIn(tmuxctl.LOCK_GLYPH, tmuxctl.TAB_FORMAT)

    def test_only_collapsed_tabs_carry_a_one_cell_glyph(self):
        self.assertFalse(hasattr(tmuxctl, "EXPANDED_GLYPH"))
        self.assertEqual(tmuxctl.COLLAPSED_MARK, "\u2581 ")
        for glyph in (tmuxctl.COLLAPSED_GLYPH, "\u2502"):
            with self.subTest(glyph=glyph):
                self.assertEqual(len(glyph), 1)
                self.assertNotIn(unicodedata.east_asian_width(glyph), ("W", "F"))
                self.assertEqual(unicodedata.combining(glyph), 0)

    def test_key_hint_words(self):
        s = dict(defaults(), shell="off")
        self.assertEqual(tmuxctl.key_hint(s),
                         "Ctrl+b: pause goto interrupt lock help menu quit")
        self.assertEqual(tmuxctl.key_hint(dict(s, hold_key="x", menu_chord="F6"), "<%s>", "[%s]"),
                         "[Ctrl+b] <x>:pause <g>oto <i>nterrupt <l>ock <h>elp <m>enu <q>uit | F6:menu")
        self.assertEqual(tmuxctl.key_hint(dict(s, goto_key="Tab"), "<%s>"),
                         "Ctrl+b: <p>ause <Tab>:goto <i>nterrupt <l>ock <h>elp <m>enu <q>uit")
        self.assertEqual(tmuxctl.key_hint(dict(s, interrupt_key="C-x", interrupt_chord="F8")),
                         "Ctrl+b: pause goto Ctrl+x:interrupt lock help menu quit | F8:interrupt")


def render_condition(text, name, truth):
    """Resolve the `#{?name,...}` conditionals as tmux does for one truth value."""
    branch = re.compile(r"#\{\?%s,([^,{}]*),([^,{}]*)\}" % re.escape(name))
    return branch.sub(lambda m: m.group(1 if truth else 2), text)


def resolve_pane(text, values):
    """Resolve a split pane format for one pane: `held` in the holding window or not."""
    text = text.replace(tmuxctl.HELD_CONDITION, "1" if values["held"] else "0")
    for name in ("window_zoomed_flag", "pane_active"):
        bit = "1" if values[name] else "0"
        text = text.replace("#{%s}" % name, bit).replace("#{?%s," % name, "#{?%s," % bit)
    branch = re.compile(r"#\{\?([01]),([^,{}]*),([^,{}]*)\}")
    while True:
        resolved = branch.sub(lambda m: m.group(2 if m.group(1) == "1" else 3), text)
        if resolved == text:
            return text
        text = resolved


def render_state(text, state):
    """Resolve the state conditions of `text` for the state option value `state`."""
    text = text.replace("#{?#{@runpi_state},", "#{?%d," % bool(state))
    text = text.replace("#{@runpi_state}", state)
    text = re.sub(r"#\{==:([^,{}]*),([^,{}]*)\}",
                  lambda m: "1" if m.group(1) == m.group(2) else "0", text)
    text = re.sub(r"#\{\|\|:([01]),([01])\}", lambda m: str(int("1" in m.groups())), text)
    branch = re.compile(r"#\{\?([01]),([^,{}]*),([^,{}]*)\}")
    while True:
        resolved = branch.sub(lambda m: m.group(2 if m.group(1) == "1" else 3), text)
        if resolved == text:
            return text
        text = resolved


def resolve_window(text, values):
    """Resolve a tabs window format for one window: `shell` (its name) and `start` (first entry).

    The labels become `LABEL` (collapsed) and `CURRENT` (current window).
    """
    text = text.replace(tmuxctl._tab_label(tmuxctl.COLLAPSED_MARK, "", "#W"), "LABEL")
    text = text.replace(tmuxctl._tab_label("", tmuxctl.ICONS_FORMAT, "#W"), "CURRENT")
    text = text.replace("#{?%s," % tmuxctl.SHELL_WINDOW_CONDITION,
                        "#{?%d," % values["shell"])
    text = text.replace("#{?window_start_flag,", "#{?%d," % values["start"])
    branch = re.compile(r"#\{\?([01]),([^,{}]*),([^,{}]*)\}")
    while True:
        resolved = branch.sub(lambda m: m.group(2 if m.group(1) == "1" else 3), text)
        if resolved == text:
            return text
        text = resolved


def render(text, prefix):
    """Resolve the client_prefix conditionals for one client state."""
    return render_condition(text, "client_prefix", prefix)


def plain(text):
    """Status text as shown without the prefix and active words, without its styles."""
    idle = helpers.resolve_conditions(text, tmuxctl.hint_conditions(True).values(), False)
    idle = helpers.resolve_conditions(idle, tmuxctl.hint_conditions(False).values(), False)
    return re.sub(r"#\[[^]]*\]", "", render(idle, False))


def wide_format(*args, **kwargs):
    """`status_format` text as a client at least as wide as the threshold shows it."""
    return helpers.wide_status(tmuxctl.status_format(*args, **kwargs))


def active(text, actions, split=False):
    """Status text with the hint words of `actions` active and all others idle."""
    conditions = tmuxctl.hint_conditions(split)
    on = [conditions[a] for a in actions]
    text = helpers.resolve_conditions(text, on, True)
    return helpers.resolve_conditions(text, set(conditions.values()) - set(on), False)


class StatusFormatTest(unittest.TestCase):
    STATE = " #(x)"

    def test_normal_format_underlines_keys_without_bold(self):
        text = render(active(wide_format(dict(defaults(), shell="off"), "x"), ()),
                      False)
        key = "#[%s]%%s#[default]" % render(tmuxctl.HINT_KEY_STYLE, False)
        self.assertEqual(text, "Ctrl+b: %sause %soto %snterrupt %sock %selp %senu %suit" % (
            key % "p", key % "g", key % "i", key % "l", key % "h", key % "m", key % "q")
            + self.STATE)
        self.assertEqual(plain(text),
                         "Ctrl+b: pause goto interrupt lock help menu quit" + self.STATE)

    def test_prefix_held_format_highlights_prefix_and_bolds_keys(self):
        text = render(active(wide_format(dict(defaults(), quit_chord="F12",
                                                         shell="off"), "x"), ()), True)
        key = "#[%s]%%s#[default]" % render(tmuxctl.HINT_KEY_STYLE, True)
        self.assertEqual(text, "#[%s] Ctrl+b #[default] " % tmuxctl.PREFIX_NAME_STYLE
                         + "%sause %soto %snterrupt %sock %selp %senu %suit | F12:quit" % (
                             key % "p", key % "g", key % "i", key % "l", key % "h", key % "m",
                             key % "q")
                         + self.STATE)

    def test_active_words_are_highlighted_with_padding(self):
        s = dict(defaults(), shell="on", hold_chord="M-,")
        text = render(wide_format(s, "x", split=True), False)
        on = "#[%s]" % tmuxctl.HINT_ACTIVE_STYLE
        key = "#[%s]%%s#[default]" % render(tmuxctl.HINT_KEY_STYLE, False)
        for action, word, chord in (("hold", "pause", True), ("lock", "lock", False),
                                    ("shell", "shell", False), ("zoom", "zoom", False),
                                    ("help", "help", False), ("menu", "menu", False)):
            with self.subTest(word=word):
                shown = active(text, [action], split=True)
                want = "%s %s%s%s #[default]" % (on, key % word[0], on, word[1:])
                self.assertEqual(shown.count(want), 1)
                self.assertEqual(shown.count(on), 4 if chord else 2)
                if chord:
                    self.assertEqual(shown.count("%s Alt+,%s:pause #[default]" % (on, on)), 1)
                self.assertEqual(re.sub(r"#\[[^]]*\]", "", shown).count(" %s " % word), 1)
        idle = active(text, [], split=True)
        self.assertEqual(idle.count(tmuxctl.HINT_ACTIVE_STYLE), 0)
        self.assertEqual(plain(text), "Ctrl+b: pause goto interrupt lock help menu quit "
                                      "shell zoom | Alt+,:pause #(x)")

    def test_adjacent_highlights_stay_apart(self):
        s = dict(defaults(), shell="on")
        on = "#[%s]" % tmuxctl.HINT_ACTIVE_STYLE
        shown = render(active(wide_format(s, "x", split=True), ["shell", "zoom"],
                              split=True), True)
        self.assertEqual(shown.count("hell #[default] %s " % on), 1)
        self.assertTrue(shown.endswith("oom #[default] #(x)"))
        shown = render(active(wide_format(dict(s, quit_key=None, shell="off"), "x"),
                              ["hold"]), True)
        self.assertTrue(shown.startswith("#[%s] Ctrl+b #[default] %s " % (
            tmuxctl.PREFIX_NAME_STYLE, on)))

    def test_hint_conditions_follow_their_state_sources(self):
        tabs, split = tmuxctl.hint_conditions(False), tmuxctl.hint_conditions(True)
        self.assertEqual(sorted(tabs), ["help", "hold", "lock", "menu", "shell", "zoom"])
        for conditions in (tabs, split):
            self.assertEqual(conditions["hold"], "#{@runpi_pause}")
            self.assertEqual(conditions["lock"], "#{%s}" % tmuxctl.LOCK_OPTION)
            self.assertEqual(conditions["zoom"], "#{window_zoomed_flag}")
            self.assertEqual(conditions["help"], "#{@runpi_help}")
            self.assertEqual(conditions["menu"], "#{@runpi_menu}")
        self.assertEqual(tabs["shell"], tmuxctl.SHELL_WINDOW_CONDITION)
        pane = "#{?#{==:#{@runpi_name},shell},1,}"
        self.assertEqual(split["shell"], "#{P:%s,%s}" % (pane, pane))

    def test_launch_hint_stays_plain_text(self):
        s = dict(defaults(), shell="on", hold_chord="M-p")
        for split in (False, True):
            with self.subTest(split=split):
                line = tmuxctl.hint_line(s, split)
                self.assertEqual(line.count("#"), 0)
                self.assertTrue(line.startswith("Ctrl+b: pause goto interrupt lock "))

    def test_hint_options_are_display_only(self):
        tmux = tmuxctl.Tmux("S1", os.path.join(os.sep, "nonexistent", "tmux"))
        for mark in (tmux.mark_pause, tmux.mark_menu):
            with self.subTest(mark=mark.__name__):
                mark(True)
                mark(False)

    def test_format_without_keys_is_only_the_live_state(self):
        keys = {k: None for k in tmuxctl.KEY_NAMES}
        self.assertEqual(wide_format(dict(defaults(), **keys), "x"), "#(x)")

    def test_launch_format_has_no_approval_settings(self):
        s = dict(defaults(), auto_start="clean", auto_max_steps=3)
        for prefix in (False, True):
            with self.subTest(prefix=prefix):
                self.assertNotIn("auto-", render(wide_format(s, "x"), prefix))

    def test_status_flags_carry_launch_values(self):
        s = dict(defaults(), auto_start="clean", auto_end_bytes=500, auto_max_steps=3)
        self.assertEqual(tmuxctl.status_flags(s),
                         ["--auto-start", "clean", "--auto-end-bytes", "500",
                          "--auto-reopen", "on", "--auto-max-steps", "3"])

    def test_prefix_held_keeps_bar_background(self):
        style = tmuxctl.STATUS_STYLE
        self.assertEqual(render(style, True), render(style, False))
        self.assertNotIn("client_prefix", style)

    def test_tab_separator_stays_visible_on_the_bar(self):
        sep = tmuxctl.TAB_SEPARATOR
        self.assertNotIn("bg=", sep)
        self.assertNotIn("fg=%s]" % tmuxctl.BAR_BG, sep)

    def test_styles_use_the_dracula_palette(self):
        style = tmuxctl.STATUS_STYLE
        self.assertEqual(render(style, False), "fg=#f8f8f2,bg=#282a36")
        self.assertEqual(render(style, True), "fg=#f8f8f2,bg=#282a36")
        self.assertEqual(tmuxctl.TAB_STYLE, "fg=#f8f8f2,bg=#44475a")
        self.assertEqual(tmuxctl.CURRENT_TAB_STYLE, "fg=#282a36,bg=#bd93f9,bold")
        self.assertEqual(tmuxctl.PREFIX_NAME_STYLE, "fg=#282a36 bg=#ff79c6 bold")
        self.assertEqual(render(tmuxctl.HINT_KEY_STYLE, False), "underscore")
        self.assertEqual(render(tmuxctl.HINT_KEY_STYLE, True), "underscore bold")
        self.assertFalse(hasattr(tmuxctl, "PREFIX_KEY_STYLE"))
        self.assertEqual(tmuxctl.TAB_SEPARATOR, "#[fg=#44475a]\u2502#[default]")
        self.assertFalse(hasattr(tmuxctl, "COLLAPSED_TAB_STYLE"))
        self.assertFalse(hasattr(tmuxctl, "DRACULA_PREFIX_BACKGROUND"))
        self.assertEqual(tmuxctl.AUTO_STYLE, "fg=#282a36,bg=#ffb86c,bold")
        self.assertEqual(tmuxctl.DRACULA_CYAN, "#8be9fd")
        self.assertEqual(tmuxctl.CARD_STYLE, "fg=#282a36 bg=#f1fa8c bold")
        self.assertEqual(tmuxctl.HINT_ACTIVE_STYLE, "fg=#282a36 bg=#8be9fd bold")
        self.assertEqual(tmuxctl.AUTO_MARK, "#[fg=#282a36,bg=#ffb86c,bold] auto #[default]")

    def test_color_literals_only_in_palette_constants(self):
        with open(tmuxctl.__file__, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        color = re.compile(r"#[0-9a-fA-F]{6}\b|colour\d+")
        palette = re.compile(r'DRACULA_[A-Z_]+ = "#[0-9a-f]{6}"')
        found = [l for l in lines if color.search(l)]
        self.assertEqual(len(found), 8)
        for line in found:
            with self.subTest(line=line):
                self.assertTrue(palette.fullmatch(line))

    def test_no_prefix_label_in_look(self):
        cmds = tmuxctl.Tmux("S1").look_commands(defaults())
        self.assertEqual([a for c in cmds for a in c if "PREFIX" in a], [])
        self.assertFalse(hasattr(tmuxctl, "PREFIX_LABEL"))
        self.assertFalse(hasattr(tmuxctl, "PREFIX_KEYS_STYLE"))


def click_command(tmux, status_range):
    """Follow the tab click binding as tmux does for one `mouse_status_range`."""
    (bind,) = [c[3:] for c in tmux.look_commands(defaults()) if tmuxctl.TAB_CLICK_KEY in c]
    if bind[:3] != ["bind-key", "-n", "MouseDown1Status"]:
        raise AssertionError("unexpected click binding %r" % bind[:3])
    command, pattern = bind[3:], r"#\{==:#\{mouse_status_range\},(\w+)\}"
    while command[0] == "if-shell" and re.fullmatch(pattern, command[2]):
        tab = re.fullmatch(pattern, command[2]).group(1)
        command = shlex.split(command[3] if tab == status_range else command[4])
    return command


class SplitLayoutTest(helpers.TmpDirCase):
    PANES = {"agent": "%3", "run": "%4"}
    SHELL_PANES = {"agent": "%3", "run": "%4", "shell": "%5"}

    def calls(self):
        with open(os.path.join(self.tmp, "tmux.log")) as handle:
            return [json.loads(line)[2:] for line in handle]

    def split(self, windows=""):
        return tmuxctl.Tmux("S1", helpers.make_stub_tmux(self.tmp, windows), self.PANES)

    def test_resolve_layout_by_launch_width(self):
        s = dict(defaults(), layout="auto", split_min_cols=160)
        for columns, want in ((159, "tabs"), (160, "split"), (400, "split"), (None, "tabs")):
            with self.subTest(columns=columns):
                self.assertEqual(tmuxctl.resolve_layout(s, columns), want)
        self.assertEqual(tmuxctl.resolve_layout(dict(s, layout="tabs"), 999), "tabs")
        self.assertEqual(tmuxctl.resolve_layout(dict(s, layout="split"), 10), "split")

    def test_pane_ids_are_validated(self):
        self.assertEqual(tmuxctl.parse_panes("%3,%4"), self.PANES)
        self.assertEqual(tmuxctl.pane_flags(self.PANES), ["--panes", "%3,%4"])
        self.assertEqual(tmuxctl.pane_flags(None), [])
        self.assertEqual(tmuxctl.parse_panes("%3,%4,%5"), self.SHELL_PANES)
        self.assertEqual(tmuxctl.pane_flags(self.SHELL_PANES), ["--panes", "%3,%4,%5"])
        for text in ("", "%3", "%3,4", "%3,%4,5", "%3,%4,%5,%6", "a,b", "%3,%4x"):
            with self.subTest(text=text), self.assertRaises(tmuxctl.TmuxError):
                tmuxctl.parse_panes(text)

    def test_split_start_commands(self):
        first, second, select = tmuxctl.Tmux("S1").start_commands(["pi"], ["serve"], "/w", 70)
        self.assertEqual(first[-4:-1], ["-P", "-F", "#{pane_id}"])
        self.assertEqual(second[3:], ["split-window", "-h", "-d", "-l", "30%", "-t",
                                      "run-pi-S1:agent", "-c", "/w", "-P", "-F", "#{pane_id}",
                                      tmuxctl.Tmux("S1").run_shell(["serve"])])
        self.assertEqual(select[3:], ["select-window", "-t", "run-pi-S1:agent"])
        tabs = tmuxctl.Tmux("S1").start_commands(["pi"], ["serve"], "/w")
        self.assertNotIn("-P", tabs[0])
        self.assertEqual(tabs[1][3], "new-window")

    def test_shell_start_commands(self):
        tmux = tmuxctl.Tmux("S1")
        print_id = ["-P", "-F", "#{pane_id}"]
        for ratio, index, name, extra in ((None, "run-pi-S1:2", "shell", []),
                                          (70, "run-pi-S1:1", "collapsed", print_id)):
            with self.subTest(ratio=ratio):
                plain = tmux.start_commands(["pi"], ["serve"], "/w", ratio)
                cmds = tmux.start_commands(["pi"], ["serve"], "/w", ratio, ["env", "sh", "-l"])
                self.assertEqual(cmds[:1] + cmds[2:], plain)
                self.assertEqual(cmds[1][3:], ["new-window", "-d", "-t", index, "-n", name,
                                               "-c", "/w"] + extra + ["env sh -l"])

    def test_shell_pane_is_named_only_with_shell(self):
        on = dict(defaults(), shell="on")
        def names(panes):
            look = tmuxctl.Tmux("S1", panes=panes).look_commands(on)
            self.assertEqual([c for c in look if "run-pi-S1:shell" in c], [])
            return [c[-3:] for c in look if tmuxctl.PANE_NAME_OPTION in c]
        named = [["%3", "@runpi_name", "agent"], ["%4", "@runpi_name", "run"]]
        self.assertEqual(names(self.PANES), named)
        self.assertEqual(names(self.SHELL_PANES), named + [["%5", "@runpi_name", "shell"]])

    def test_split_state_select_and_ring_target_panes(self):
        tmux = self.split()
        tmux.set_state("run", "confirm")
        tmux.set_state("run", "")
        tmux.select("agent")
        tmux.ring("agent")
        self.assertEqual(self.calls(), [
            ["set-option", "-p", "-t", "%4", "@runpi_state", "confirm"],
            ["set-option", "-p", "-u", "-t", "%4", "@runpi_state"],
            ["select-pane", "-Z", "-t", "%3", ";"] + leave_copy("%3"),
            ["display-message", "-p", "-t", "%3", "#{pane_tty}"]])

    def test_split_goto_selects_pane(self):
        self.assertEqual(self.split("agent\treply\nrun\tconfirm\n\tconfirm\n").goto(), "run")
        calls = self.calls()
        self.assertEqual(calls[0][:4], ["list-panes", "-s", "-t", "run-pi-S1"])
        self.assertEqual(calls[-1], ["select-pane", "-Z", "-t", "%4", ";"] + leave_copy("%4"))

    def test_split_goto_ignores_unnamed_panes(self):
        self.assertIsNone(self.split("\tconfirm\n").goto())
        self.assertEqual([c[0] for c in self.calls()], ["list-panes"])

    def test_ctl_goto_with_panes(self):
        stub = helpers.make_stub_tmux(self.tmp, "agent\treply\nrun\t\n")
        out = io.StringIO()
        argv = ["-s", "S1", "goto", "--tmux", stub, "--panes", "%3,%4"]
        self.assertEqual(ctl.ctl_main(argv, {}, out), 0)
        self.assertEqual(self.calls()[-1],
                         ["select-pane", "-Z", "-t", "%3", ";"] + leave_copy("%3"))
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(ctl.ctl_main(argv[:-1] + ["bad"], {}, out), 2)
        self.assertIn("--panes expects", err.getvalue())

    def test_split_look_and_status(self):
        tmux = tmuxctl.Tmux("S1", panes=self.PANES)
        look = [c[3:] for c in tmux.look_commands(defaults())]
        for cmd in (["set-option", "-wg", "pane-border-status", "top"],
                    ["set-option", "-wg", "pane-border-format", tmuxctl.PANE_BORDER_FORMAT],
                    ["set-option", "-wg", "pane-border-style", "fg=#44475a"],
                    ["set-option", "-wg", "pane-active-border-style", "fg=#44475a"],
                    ["set-option", "-p", "-t", "%3", "@runpi_name", "agent"],
                    ["set-option", "-p", "-t", "%4", "@runpi_name", "run"]):
            with self.subTest(cmd=cmd[2]):
                self.assertEqual(look.count(cmd), 1)
        self.assertIn("#{@runpi_name}", tmuxctl.PANE_BORDER_FORMAT)
        self.assertIn("#{@runpi_state}", tmuxctl.PANE_BORDER_FORMAT)
        self.assertFalse(hasattr(tmuxctl, "PANE_ACTIVE_BORDER_STYLE"))
        tabs = tmuxctl.Tmux("S1").look_commands(defaults())
        self.assertEqual([c for c in tabs if any("pane-" in a for a in c)], [])
        ui = tmux.ui_commands(dict(defaults(), shell="off"), ["ctl"])
        (status,) = [c for c in ui if "status-right" in c]
        self.assertTrue(status[-1].startswith(tmuxctl.PANE_WAITING_CARDS))

    def test_pane_title_style_follows_pane_active(self):
        self.assertEqual(tmuxctl.PANE_TITLE_STYLE,
                         "#{?pane_active,fg=#282a36 bg=#bd93f9 bold,fg=#f8f8f2 bg=#44475a}")
        fmt = tmuxctl.PANE_BORDER_FORMAT
        self.assertTrue(fmt.startswith("#[%s] " % tmuxctl.PANE_TITLE_STYLE))
        self.assertTrue(fmt.endswith(" #[default]"))
        for active, want in ((True, tmuxctl.CURRENT_TAB_STYLE), (False, tmuxctl.TAB_STYLE)):
            with self.subTest(active=active):
                title = render_condition(fmt, "pane_active", active)
                self.assertTrue(title.startswith("#[%s] " % want.replace(",", " ")))

    def test_split_hold_and_goto_pass_pane_ids(self):
        tmux = tmuxctl.Tmux("S1", panes=self.PANES)
        ui = tmux.ui_commands(dict(defaults(), shell="off"), ["ctl"])
        (hold,) = [c for c in ui if c[3:5] == ["bind-key", "p"]]
        self.assertEqual(hold.count("select-pane"), 1)
        self.assertEqual(hold[hold.index("select-pane") + 1:hold.index("select-pane") + 4],
                         ["-Z", "-t", "%4"])
        self.assertNotIn("select-window", hold)
        menu = tmux.menu_command(dict(defaults(), shell="off"), ["ctl"])
        expanding = [a for a in menu if "select-pane -Z -t %4" in a]
        self.assertEqual([" hold --tmux tmux --panes %3,%4 2>&1" in a or " interrupt 2>&1" in a
                          for a in expanding],
                         [True, True])
        self.assertEqual(len([a for a in menu if "goto --tmux tmux --panes %3,%4" in a]), 1)
        self.assertEqual(tmux.menu_flags(defaults(), ["ctl"]).count("--panes"), 1)

    def test_split_tab_bar_replaces_window_tab(self):
        look = tmuxctl.Tmux("S1", panes=self.PANES).look_commands(defaults())
        opts = {c[-2]: c[-1] for c in look if c[3] == "set-option"}
        for name, want in (("window-status-format", tmuxctl.SPLIT_TAB_FORMAT),
                           ("window-status-current-format", tmuxctl.SPLIT_TAB_FORMAT),
                           ("window-status-style", "default"),
                           ("window-status-current-style", "default"),
                           ("window-status-separator", "")):
            with self.subTest(option=name):
                self.assertEqual(opts[name], want)

    def test_tabs_layout_draws_styles_and_separators_in_window_tabs(self):
        look = tmuxctl.Tmux("S1").look_commands(defaults())
        opts = {c[-2]: c[-1] for c in look if c[3] == "set-option"}
        for name, want in (("window-status-format", tmuxctl.TAB_FORMAT),
                           ("window-status-current-format", tmuxctl.CURRENT_TAB_FORMAT),
                           ("window-status-style", "default"),
                           ("window-status-current-style", "default"),
                           ("window-status-separator", "")):
            with self.subTest(option=name):
                self.assertEqual(opts[name], want)
        self.assertEqual([c for c in look if tmuxctl.TAB_CLICK_KEY in c], [])

    def test_tabs_shell_tab_shows_only_while_current(self):
        sep = tmuxctl.TAB_SEPARATOR
        inactive = "#[%s]" % tmuxctl.TAB_STYLE.replace(",", " ")
        active = "#[%s]" % tmuxctl.CURRENT_TAB_STYLE.replace(",", " ")
        for text, shell, start, want in (
                (tmuxctl.TAB_FORMAT, 0, 1, inactive + "LABEL#[default]"),
                (tmuxctl.TAB_FORMAT, 0, 0, sep + inactive + "LABEL#[default]"),
                (tmuxctl.TAB_FORMAT, 1, 0, ""),
                (tmuxctl.CURRENT_TAB_FORMAT, 1, 0, sep + active + "CURRENT#[default]"),
                (tmuxctl.CURRENT_TAB_FORMAT, 0, 1, active + "CURRENT#[default]")):
            values = {"shell": shell, "start": start}
            with self.subTest(current=text is tmuxctl.CURRENT_TAB_FORMAT, **values):
                self.assertEqual(resolve_window(text, values), want)

    def test_split_tab_label_matches_window_tab(self):
        name = "#{@runpi_name}"
        loops = []
        for tab in ("agent", "run", "shell"):
            label = tmuxctl._tab_label(tmuxctl.PANE_TAB_MARK, tmuxctl.PANE_ICONS, tab)
            sep = "" if tab == "agent" else tmuxctl.TAB_SEPARATOR
            text = "#[default]%s#[range=user|%s]#[%s]%s#[norange default]" % (
                sep, tab, tmuxctl.PANE_TAB_STYLE, label)
            if tab == "shell":
                text = "#{?%s,,%s}" % (tmuxctl.HELD_CONDITION, text)
            item = "#{?#{==:%s,%s},%s,}" % (name, tab, text)
            panes = "#{P:%s,%s}" % (item, item)
            loops.append("#{W:%s,%s}" % (panes, panes))
        self.assertEqual(tmuxctl.SPLIT_TAB_FORMAT,
                         "#{?#{==:#{window_name},agent},%s,}" % "".join(loops))

    def test_split_tab_states_match_pane_titles(self):
        self.assertEqual(tmuxctl.PANE_EXPANDED, "#{?#{==:#{window_name},collapsed},0,"
                                                "#{?window_zoomed_flag,#{pane_active},1}}")
        self.assertEqual(tmuxctl.PANE_TAB_STYLE,
                         "#{?#{?#{==:#{window_name},collapsed},0,#{pane_active}},"
                         "fg=#282a36 bg=#bd93f9 bold,fg=#f8f8f2 bg=#44475a}")
        active = tmuxctl.CURRENT_TAB_STYLE.replace(",", " ")
        inactive = tmuxctl.TAB_STYLE.replace(",", " ")
        expanded, collapsed = "", tmuxctl.COLLAPSED_MARK
        for held, zoomed, pane_active, style, mark in (
                (False, False, True, active, expanded),
                (False, False, False, inactive, expanded),
                (False, True, True, active, expanded),
                (False, True, False, inactive, collapsed),
                (True, False, True, inactive, collapsed),
                (True, False, False, inactive, collapsed)):
            values = {"held": held, "window_zoomed_flag": zoomed, "pane_active": pane_active}
            with self.subTest(**values):
                self.assertEqual(resolve_pane(tmuxctl.PANE_TAB_STYLE, values), style)
                self.assertEqual(resolve_pane(tmuxctl.PANE_TAB_MARK, values), mark)
                if not held:
                    self.assertEqual(resolve_pane(tmuxctl.PANE_TITLE_STYLE, values), style)

    def test_tab_states_keep_styles_while_prefix_held(self):
        look = tmuxctl.Tmux("S1", panes=self.PANES).look_commands(defaults())
        tabs = {c[-2]: c[-1] for c in look if c[3] == "set-option"}
        for name in ("window-status-format", "window-status-style"):
            with self.subTest(option=name):
                self.assertNotIn("client_prefix", tabs[name])
        for name in ("PANE_TAB_STYLE", "PANE_TAB_MARK", "TAB_FORMAT", "CURRENT_TAB_FORMAT",
                     "TAB_SEPARATOR"):
            with self.subTest(constant=name):
                self.assertNotIn("client_prefix", getattr(tmuxctl, name))

    def click(self, tmux, status_range):
        return click_command(tmux, status_range)

    def test_tab_click_expands_the_clicked_tab(self):
        tmux = tmuxctl.Tmux("S1", panes=self.PANES)
        for status_range, pane in (("agent", "%3"), ("run", "%4")):
            with self.subTest(range=status_range):
                self.assertEqual(self.click(tmux, status_range),
                                 ["select-pane", "-Z", "-t", pane])
                self.assertEqual(tuple(self.click(tmux, status_range)),
                                 tmux.expand_command(status_range))
        self.assertEqual(self.click(tmux, "window"), ["select-window", "-t", "="])


def leave_copy(target):
    """The tmux command `front_command` appends to leave copy mode in `target`."""
    return ["if-shell", "-F", "-t", target, tmuxctl.COPY_MODE_CONDITION,
            "send-keys -t %s -X cancel" % target]


class CommandModel:
    """Runs tmux command lists the way tmux splits them at `;`."""

    def run_text(self, text):
        self.run_chain(shlex.split(text))

    def run_chain(self, argv):
        argv = list(argv)
        while argv:
            end = argv.index(";") if ";" in argv else len(argv)
            self.run(argv[:end])
            argv = argv[end + 1:]

    def branch(self, truth, branches):
        chosen = branches[0] if truth else (branches[1:] or [None])[0]
        if chosen:
            self.run_text(chosen)


class PaneModel(CommandModel):
    """Split windows as tmux keeps them: pane order per window and the active position.

    Runs the subset of tmux commands the split layout emits; storing the
    active pane as a position matches `swap-pane -d`, which keeps it.
    `state` maps panes to their state option, `options` holds the session
    options that are set (lock, manual focus).
    """

    def __init__(self, panes):
        self.windows = {"agent": [panes["agent"], panes["run"]]}
        self.active = {"agent": 0}
        if "shell" in panes:
            self.windows["collapsed"] = [panes["shell"]]
            self.active["collapsed"] = 0
        self.copy = set()
        self.zoomed = False
        self.state = {}
        self.options = set()
        self.dead = set()

    def window_of(self, pane):
        (window,) = [w for w, panes in self.windows.items() if pane in panes]
        return window

    def place(self):
        """(left, right, held, active) panes of the split layout."""
        main = self.windows["agent"]
        return (main[0], main[1], self.windows["collapsed"][0], main[self.active["agent"]])

    def front(self):
        """The active pane of the agent window (the shown one while zoomed)."""
        return self.windows["agent"][self.active["agent"]]

    def run(self, argv):
        name, args = argv[0], list(argv[1:])
        if name == "if-shell" and args[:2] == ["-F", "-t"]:
            pane = args[2]
            window = self.window_of(pane)
            held = window == tmuxctl.WINDOW_HOLD
            zoomed = window == "agent" and self.zoomed
            active = self.windows[window][self.active[window]] == pane
            truth = {tmuxctl.HELD_CONDITION: held,
                     tmuxctl.NOT_HELD_CONDITION: not held,
                     tmuxctl.COPY_MODE_CONDITION: pane in self.copy,
                     tmuxctl.NOT_ZOOMED_CONDITION: not zoomed,
                     tmuxctl.ZOOMED_CONDITION: zoomed,
                     tmuxctl.INACTIVE_CONDITION: not active,
                     tmuxctl.SHOWN_ALONE_CONDITION: zoomed and active,
                     tmuxctl.FOLLOW_CONDITION: not self.options,
                     tmuxctl.DEAD_CONDITION: pane in self.dead,
                     tmuxctl.RUN_ACTIVE_CONDITION:
                         self.state.get(pane) in ("confirm", "running")}[args[3]]
            self.branch(truth, args[4:])
        elif name == "swap-pane" and args[:1] == ["-d"]:
            source, target = args[2], args[4]
            ws, wt = self.window_of(source), self.window_of(target)
            i, j = self.windows[ws].index(source), self.windows[wt].index(target)
            self.windows[ws][i], self.windows[wt][j] = target, source
        elif name == "respawn-pane" and args[:1] == ["-t"]:
            self.dead.discard(args[1])
        elif name == "send-keys" and args[2:] == ["-X", "cancel"]:
            self.copy.remove(args[1])
        elif name == "select-pane":
            window = self.window_of(args[-1])
            self.active[window] = self.windows[window].index(args[-1])
        else:
            raise AssertionError("unexpected tmux command %r" % (argv,))


class TabsModel(CommandModel):
    """Tabs as tmux keeps them: the current and the last window of session run-pi-S1."""

    def __init__(self):
        self.current, self.last = "agent", None
        self.copy = set()
        self.state = {}
        self.options = set()
        self.dead = set()

    def window(self, target):
        """Window of `run-pi-S1:NAME`; `run-pi-S1:` is the current window."""
        session, _, name = target.partition(":")
        assert session == "run-pi-S1", target
        return name or self.current

    def select(self, window):
        if window != self.current:
            self.last, self.current = self.current, window

    def run(self, argv):
        name, args = argv[0], list(argv[1:])
        if name == "if-shell" and args[:1] == ["-F"]:
            if args[1] == "-t":
                window, rest = self.window(args[2]), args[3:]
            else:
                window, rest = self.current, args[1:]
            truth = {tmuxctl.SHELL_WINDOW_CONDITION: window == "shell",
                     tmuxctl.NOT_SHELL_WINDOW_CONDITION: window != "shell",
                     tmuxctl.RUN_WINDOW_CONDITION: window == "run",
                     tmuxctl.COPY_MODE_CONDITION: window in self.copy,
                     tmuxctl.FOLLOW_CONDITION: not self.options,
                     tmuxctl.DEAD_CONDITION: window in self.dead,
                     tmuxctl.RUN_ACTIVE_CONDITION:
                         self.state.get(window) in ("confirm", "running")}[rest[0]]
            self.branch(truth, rest[1:])
        elif name == "select-window":
            self.select(self.window(args[-1]))
        elif name == "last-window" and args == ["-t", "run-pi-S1"]:
            self.select(self.last)
        elif name == "respawn-pane" and args[:1] == ["-t"]:
            self.dead.discard(self.window(args[1]))
        elif name == "send-keys" and args[2:] == ["-X", "cancel"]:
            self.copy.remove(self.window(args[1]))
        else:
            raise AssertionError("unexpected tmux command %r" % (argv,))


class ShellPaneTest(helpers.TmpDirCase):
    PANES = {"agent": "%3", "run": "%4", "shell": "%5"}

    def setUp(self):
        super().setUp()
        self.tmux = tmuxctl.Tmux("S1", helpers.make_stub_tmux(self.tmp), self.PANES)
        self.model = PaneModel(self.PANES)

    def click(self, tab):
        self.model.run(click_command(self.tmux, tab))

    def open_shell(self):
        """Shell key; the shell tab is drawn (and clickable) only once it is open."""
        self.model.run(self.tmux.shell_command())

    def focus(self, window, send=None):
        """Broker focus call: run what `Tmux.select` (or `send`) sent to the stub tmux."""
        log = os.path.join(self.tmp, "tmux.log")
        if os.path.exists(log):
            os.unlink(log)
        (send or self.tmux.select)(window)
        with open(log) as handle:
            (argv,) = [json.loads(line)[2:] for line in handle]
        self.model.run_chain(argv)

    def test_shell_key_opens_and_hides_the_shell(self):
        self.open_shell()
        self.assertEqual(self.model.place(), ("%3", "%5", "%4", "%5"))
        self.open_shell()
        self.assertEqual(self.model.place(), ("%3", "%4", "%5", "%3"))

    def test_hiding_the_shell_fronts_the_active_side(self):
        """Run while a card waits or a step runs, else agent; lock or manual focus keep the swap."""
        for state, options, want in (("confirm", (), "%4"), ("running", (), "%4"),
                                     ("", (), "%3"), ("reply", (), "%3"),
                                     ("", (tmuxctl.LOCK_OPTION,), "%4"),
                                     ("", (tmuxctl.MANUAL_OPTION,), "%4"),
                                     ("confirm", (tmuxctl.LOCK_OPTION,), "%4")):
            with self.subTest(state=state, options=options):
                self.model = PaneModel(self.PANES)
                self.model.state["%4"] = state
                self.model.options.update(options)
                self.open_shell()
                self.open_shell()
                self.assertEqual(self.model.place(), ("%3", "%4", "%5", want))
        self.model = PaneModel(self.PANES)
        self.model.options.add(tmuxctl.LOCK_OPTION)
        self.open_shell()
        self.click("agent")
        self.open_shell()
        self.assertEqual(self.model.place(), ("%3", "%4", "%5", "%3"))

    def test_shell_tab_click_only_focuses_the_open_shell(self):
        self.open_shell()
        self.click("agent")
        self.assertEqual(self.model.place(), ("%3", "%5", "%4", "%3"))
        for _ in range(2):
            self.click("shell")
            self.assertEqual(self.model.place(), ("%3", "%5", "%4", "%5"))
        self.assertEqual(self.tmux.shell_click_command(), ("select-pane", "-Z", "-t", "%5"))

    def test_shell_key_hides_an_inactive_shell(self):
        self.open_shell()
        self.click("agent")
        self.open_shell()
        self.assertEqual(self.model.place(), ("%3", "%4", "%5", "%3"))

    def test_shell_exit_hides_the_open_shell_like_the_key(self):
        """Same places and focus as the shell key hiding it, zoomed or not, any left pane."""
        for state in ("confirm", "running", "", "reply"):
            for options in ((), (tmuxctl.LOCK_OPTION,), (tmuxctl.MANUAL_OPTION,)):
                for left, zoomed in (("agent", False), ("run", False), ("agent", True)):
                    with self.subTest(state=state, options=options, left=left, zoomed=zoomed):
                        places = []
                        for close in ("key", "exit"):
                            self.model = PaneModel(self.PANES)
                            self.model.state["%4"] = state
                            self.model.options.update(options)
                            self.open_shell()
                            self.click(left)
                            self.model.zoomed = zoomed
                            if close == "key":
                                self.open_shell()
                            else:
                                self.model.dead.add("%5")
                                self.model.run(self.tmux.shell_exit_command())
                            places.append(self.model.place())
                        self.assertEqual(places[1], places[0])
                        self.assertEqual(places[1][:3], ("%3", "%4", "%5"))

    def test_shell_key_after_exit_starts_a_new_shell_in_the_same_pane(self):
        self.open_shell()
        self.model.dead.add("%5")
        self.model.run(self.tmux.shell_exit_command())
        self.assertEqual(self.model.place(), ("%3", "%4", "%5", "%3"))
        self.open_shell()
        self.assertEqual(self.model.dead, set())
        self.assertEqual(self.model.place(), ("%3", "%5", "%4", "%5"))
        self.click("run")
        self.assertEqual(self.model.place(), ("%4", "%5", "%3", "%4"))
        self.open_shell()
        self.assertEqual(self.model.place(), ("%3", "%4", "%5", "%3"))

    def test_shell_exit_while_hidden_moves_nothing(self):
        self.model.dead.add("%5")
        self.model.run(self.tmux.shell_exit_command())
        self.assertEqual(self.model.place(), ("%3", "%4", "%5", "%3"))
        self.assertEqual(self.model.dead, {"%5"})

    def test_shell_pane_stays_after_exit_and_hooks_the_exit(self):
        on = dict(defaults(), shell="on")
        for panes, target in ((self.PANES, "%5"), (None, "run-pi-S1:shell")):
            with self.subTest(split=bool(panes)):
                tmux = tmuxctl.Tmux("S1", panes=panes)
                ui = [c[3:] for c in tmux.ui_commands(on, ["ctl"])]
                self.assertEqual([c for c in ui if c[0] == "set-hook" or "remain-on-exit" in c],
                                 [["set-option", "-p", "-t", target, "remain-on-exit", "on"],
                                  ["set-hook", "-p", "-t", target, "pane-died",
                                   shlex.join(tmux.shell_exit_command())]])
        off = tmuxctl.Tmux("S1", panes=self.PANES).ui_commands(dict(defaults(), shell="off"),
                                                                ["ctl"])
        self.assertEqual([c for c in off if "pane-died" in c or "remain-on-exit" in c], [])

    def test_agent_and_run_tabs_switch_the_left_place(self):
        self.open_shell()
        self.click("run")
        self.assertEqual(self.model.place(), ("%4", "%5", "%3", "%4"))
        self.click("agent")
        self.assertEqual(self.model.place(), ("%3", "%5", "%4", "%3"))
        self.click("run")
        self.click("shell")
        self.assertEqual(self.model.place(), ("%4", "%5", "%3", "%5"))
        self.open_shell()
        self.assertEqual(self.model.place(), ("%3", "%4", "%5", "%3"))

    def test_focus_with_the_open_shell_only_switches_the_left_place(self):
        """Not zoomed, the shell keeps the keyboard focus while agent and run swap."""
        self.open_shell()
        for window, want in (("run", ("%4", "%5", "%3", "%5")),
                             ("agent", ("%3", "%5", "%4", "%5")),
                             ("agent", ("%3", "%5", "%4", "%5"))):
            with self.subTest(window=window):
                self.focus(window)
                self.assertEqual(self.model.place(), want)

    def test_focus_keeps_a_zoomed_shell_and_fronts_over_a_zoomed_left_place(self):
        self.open_shell()
        self.model.zoomed = True
        self.focus("run")
        self.assertEqual(self.model.place(), ("%3", "%5", "%4", "%5"))
        self.model.run(["select-pane", "-t", "%3"])
        self.focus("run")
        self.assertEqual(self.model.place(), ("%4", "%5", "%3", "%4"))

    def test_focus_moves_after_the_left_pane_is_selected(self):
        self.open_shell()
        self.model.run(["select-pane", "-t", "%3"])
        self.focus("run")
        self.assertEqual(self.model.place(), ("%4", "%5", "%3", "%4"))
        self.focus("agent")
        self.assertEqual(self.model.place(), ("%3", "%5", "%4", "%3"))

    def test_focus_leaves_copy_mode_only_in_the_target(self):
        for shell in (False, True):
            with self.subTest(shell=shell):
                self.model = PaneModel(self.PANES)
                if shell:
                    self.open_shell()
                self.model.copy.update({"%3", "%4"})
                self.focus("run")
                self.assertEqual(self.model.copy, {"%3"})
                self.focus("run")
                self.assertEqual(self.model.copy, {"%3"})

    def test_tabs_focus_leaves_copy_mode_in_the_window(self):
        tmux = tmuxctl.Tmux("S1", helpers.make_stub_tmux(self.tmp))
        self.assertEqual(list(tmux.front_command("run")),
                         ["select-window", "-t", "run-pi-S1:run", ";"]
                         + leave_copy("run-pi-S1:run"))

    def views(self):
        """(name, model) per view of the split layout with the shell configured.

        plain: shell hidden, not zoomed; zoomed: shell hidden, zoomed on the
        active pane; shell: open and active, not zoomed; shell-zoomed: open,
        zoomed on the shell; left-zoomed: open, zoomed on the left place.
        """
        def make(zoomed=False, shell=False, left=False):
            self.model = PaneModel(self.PANES)
            if shell:
                self.open_shell()
            if left:
                self.model.run(["select-pane", "-t", "%3"])
            self.model.zoomed = zoomed
            return self.model
        return (("plain", lambda: make()), ("zoomed", lambda: make(zoomed=True)),
                ("shell", lambda: make(shell=True)),
                ("shell-zoomed", lambda: make(zoomed=True, shell=True)),
                ("left-zoomed", lambda: make(zoomed=True, shell=True, left=True)))

    def test_running_step_fronts_run_where_it_shares_the_place(self):
        """Both panes shown: back to agent after a card, else nothing; collapsed: run."""
        want = {"plain": (("%3", "%4", "%5", "%3"), ("%3", "%4", "%5", "%3")),
                "zoomed": (("%3", "%4", "%5", "%4"), ("%3", "%4", "%5", "%4")),
                "shell": (("%4", "%5", "%3", "%5"), ("%4", "%5", "%3", "%5")),
                "shell-zoomed": (("%3", "%5", "%4", "%5"), ("%3", "%5", "%4", "%5")),
                "left-zoomed": (("%4", "%5", "%3", "%4"), ("%4", "%5", "%3", "%4"))}
        for name, make in self.views():
            for fronted in (False, True):
                with self.subTest(view=name, fronted=fronted):
                    model = make()
                    if fronted:
                        self.focus("run")
                    model.run_chain(self.tmux.step_command(fronted))
                    self.assertEqual(model.place(), want[name][fronted])

    def test_call_return_fronts_the_agent_where_run_held_the_place(self):
        want = {"plain": ("%3", "%4", "%5", "%4"), "zoomed": ("%3", "%4", "%5", "%3"),
                "shell": ("%3", "%5", "%4", "%5"), "shell-zoomed": ("%4", "%5", "%3", "%5"),
                "left-zoomed": ("%3", "%5", "%4", "%3")}
        for name, make in self.views():
            with self.subTest(view=name):
                model = make()
                if name == "shell-zoomed":
                    self.click("run")
                    self.click("shell")
                else:
                    model.run_chain(self.tmux.step_command(False))
                    if name == "plain":
                        self.focus("run")
                model.run_chain(self.tmux.end_command())
                self.assertEqual(model.place(), want[name])

    def test_call_return_keeps_an_agent_in_front_and_its_scroll(self):
        for name, make in self.views():
            with self.subTest(view=name):
                model = make()
                before = model.place()
                model.copy.add("%3")
                model.run_chain(self.tmux.end_command())
                self.assertEqual((model.place(), model.copy), (before, {"%3"}))

    def test_focus_with_collapsed_shell_selects_the_pane(self):
        self.focus("run")
        self.assertEqual(self.model.place(), ("%3", "%4", "%5", "%4"))
        self.focus("agent")
        self.assertEqual(self.model.place(), ("%3", "%4", "%5", "%3"))

    def test_hold_and_goto_expand_like_a_click(self):
        self.open_shell()
        self.model.run(self.tmux.expand_command("run"))
        self.assertEqual(self.model.place(), ("%4", "%5", "%3", "%4"))

    def test_shell_key_binds_only_with_shell(self):
        on = dict(defaults(), shell="on")
        for panes in (self.PANES, None):
            with self.subTest(split=bool(panes)):
                tmux = tmuxctl.Tmux("S1", panes=panes)
                ui = [c[3:] for c in tmux.ui_commands(on, ["ctl"])]
                self.assertEqual([c for c in ui if c[:2] == ["bind-key", "s"]],
                                 [["bind-key", "s"] + list(tmux.shell_command())])
        off_settings = dict(defaults(), shell="off")
        off = tmuxctl.Tmux("S1").ui_commands(off_settings, ["ctl"])
        self.assertEqual([c for c in off if c[3:5] == ["bind-key", "s"]], [])

    def test_hint_lists_shell_with_shell_on_for_any_mouse(self):
        for shell, mouse, want in (("on", "on", 1), ("on", "off", 1),
                                   ("off", "on", 0), ("off", "off", 0)):
            settings = dict(defaults(), shell=shell, mouse=mouse)
            with self.subTest(shell=shell, mouse=mouse):
                self.assertEqual(tmuxctl.key_hint(settings).count(" shell"), want)
                self.assertEqual(tmuxctl.hint_line(settings).count("shell"), want)

    def test_tabs_shell_key_opens_or_leaves_the_shell_window(self):
        """Leaving the shell fronts the active side; lock or manual focus go back to the last window."""
        tmux = tmuxctl.Tmux("S1")
        self.assertEqual(tmux.shell_command()[:3],
                         ("if-shell", "-F", tmuxctl.SHELL_WINDOW_CONDITION))
        self.assertEqual(tmuxctl.SHELL_WINDOW_CONDITION, "#{==:#{window_name},shell}")
        for state, options, want in (("confirm", (), "run"), ("running", (), "run"),
                                     ("", (), "agent"), ("", (tmuxctl.LOCK_OPTION,), "run"),
                                     ("confirm", (tmuxctl.MANUAL_OPTION,), "run"),
                                     ("", (tmuxctl.MANUAL_OPTION,), "run")):
            with self.subTest(state=state, options=options):
                model = TabsModel()
                model.select("run")
                model.state["run"] = state
                model.options.update(options)
                model.run(tmux.shell_command())
                self.assertEqual(model.current, "shell")
                model.run(tmux.shell_command())
                self.assertEqual(model.current, want)

    def test_tabs_shell_exit_leaves_the_shell_window_like_the_key(self):
        tmux = tmuxctl.Tmux("S1")
        for state, options in (("confirm", ()), ("running", ()), ("", ()),
                               ("", (tmuxctl.LOCK_OPTION,)), ("confirm", (tmuxctl.MANUAL_OPTION,))):
            with self.subTest(state=state, options=options):
                views = []
                for close in ("key", "exit"):
                    model = TabsModel()
                    model.select("run")
                    model.state["run"] = state
                    model.options.update(options)
                    model.run(tmux.shell_command())
                    if close == "key":
                        model.run(tmux.shell_command())
                    else:
                        model.dead.add("shell")
                        model.run(tmux.shell_exit_command())
                    views.append(model.current)
                self.assertEqual(views[1], views[0])
                self.assertNotEqual(views[1], "shell")

    def test_tabs_shell_key_after_exit_starts_a_new_shell(self):
        tmux = tmuxctl.Tmux("S1")
        model = TabsModel()
        model.dead.add("shell")
        model.run(tmux.shell_exit_command())
        self.assertEqual(model.current, "agent")
        model.run(tmux.shell_command())
        self.assertEqual((model.current, model.dead), ("shell", set()))

    def test_zoom_key_binds_only_in_split(self):
        def binds(settings, panes):
            ui = [c[3:] for c in tmuxctl.Tmux("S1", panes=panes).ui_commands(settings, ["ctl"])]
            return [c for c in ui if c[-2:] == ["resize-pane", "-Z"]]
        self.assertEqual(binds(defaults(), self.PANES), [["bind-key", "z", "resize-pane", "-Z"]])
        self.assertEqual(binds(dict(defaults(), zoom_key=None, zoom_chord="M-z"), self.PANES),
                         [["bind-key", "-n", "M-z", "resize-pane", "-Z"]])
        self.assertEqual(binds(dict(defaults(), zoom_key=None), self.PANES), [])
        self.assertEqual(binds(defaults(), None), [])

    def test_zoom_hint_only_in_split(self):
        s = dict(defaults(), shell="off")
        self.assertEqual(tmuxctl.key_hint(s, split=True),
                         "Ctrl+b: pause goto interrupt lock help menu quit zoom")
        self.assertEqual(tmuxctl.key_hint(dict(s, zoom_chord="F9"), split=True).count("F9:zoom"), 1)
        self.assertEqual(tmuxctl.hint_line(s).count("zoom"), 0)
        self.assertEqual(tmuxctl.hint_line(s, split=True).count(" zoom "), 1)
        for panes, want in ((self.PANES, 1), (None, 0)):
            with self.subTest(split=bool(panes)):
                ui = tmuxctl.Tmux("S1", panes=panes).ui_commands(s, ["ctl"])
                (right,) = [c[-1] for c in ui if "status-right" in c]
                self.assertEqual(plain(helpers.wide_status(right)).count(" zoom "), want)


class FollowFocusTest(unittest.TestCase):
    """Broker focus commands in tabs and in split without a shell pane."""
    PANES = {"agent": "%3", "run": "%4"}

    def test_split_without_shell_follows_the_active_side_only_when_zoomed(self):
        tmux = tmuxctl.Tmux("S1", panes=self.PANES)
        for zoomed in (False, True):
            for fronted in (False, True):
                with self.subTest(zoomed=zoomed, fronted=fronted):
                    model = PaneModel(self.PANES)
                    model.zoomed = zoomed
                    if fronted:
                        model.run_chain(tmux.auto_command("run"))
                    model.run_chain(tmux.step_command(fronted))
                    self.assertEqual(model.front(), "%4" if zoomed else "%3")
                    model.run_chain(tmux.auto_command("run"))
                    model.copy.add("%3")
                    model.run_chain(tmux.end_command())
                    self.assertEqual(model.front(), "%3" if zoomed else "%4")
                    self.assertEqual(model.copy, set() if zoomed else {"%3"})

    def test_tabs_front_run_while_it_is_active_and_the_agent_on_return(self):
        tmux = tmuxctl.Tmux("S1")
        model = TabsModel()
        model.run_chain(tmux.step_command(False))
        self.assertEqual(model.current, "run")
        model.copy.add("run")
        model.run_chain(tmux.step_command(True))
        self.assertEqual((model.current, model.copy), ("run", set()))
        model.run_chain(tmux.end_command())
        self.assertEqual(model.current, "agent")
        model.copy.add("agent")
        model.run_chain(tmux.end_command())
        self.assertEqual((model.current, model.copy), ("agent", {"agent"}))

    def test_tabs_never_switch_away_from_the_shell_window(self):
        tmux = tmuxctl.Tmux("S1")
        for command in (tmux.auto_command("run"), tmux.auto_command("agent"),
                        tmux.step_command(False), tmux.step_command(True),
                        tmux.end_command()):
            with self.subTest(command=command[:5]):
                model = TabsModel()
                model.select("shell")
                model.run_chain(command)
                self.assertEqual(model.current, "shell")

    def test_manual_focus_launch_sets_the_session_option(self):
        for focus, want in (("manual", 1), ("auto", 0)):
            with self.subTest(focus=focus):
                ui = tmuxctl.Tmux("S1").ui_commands(dict(defaults(), focus=focus), ["ctl"])
                mark = ["set-option", "-t", "run-pi-S1", tmuxctl.MANUAL_OPTION, "1"]
                self.assertEqual([c[3:] for c in ui].count(mark), want)


class CompactStatusTest(unittest.TestCase):
    SETTINGS = dict(defaults(), shell="off")

    def test_narrow_client_shows_only_the_menu_hint(self):
        text = tmuxctl.status_format(self.SETTINGS, "x", left_width=20)
        width, narrow, wide = helpers.status_branches(text)
        self.assertTrue(text.startswith("#{?#{e|<:#{client_width},%d}," % width))
        self.assertEqual(plain(narrow), "Ctrl+b: menu #(x)")
        self.assertEqual(plain(wide), "Ctrl+b: pause goto interrupt lock help menu quit #(x)")
        self.assertEqual(render(active(narrow, ["menu"]), False).count(
            tmuxctl.HINT_ACTIVE_STYLE), 2)

    def test_threshold_is_derived_from_hints_left_part_and_state(self):
        s = self.SETTINGS
        reserve = tmuxctl.display_width(tmuxctl.state_reserve_text(s))
        self.assertEqual(reserve, len(" agent: confirm  ") + len(tmuxctl.AUTO_TEXT)
                         + len(" HOLD all (auto limit reached) | 59:59"))
        for split, left in ((False, 0), (False, 20), (True, 20)):
            with self.subTest(split=split, left=left):
                hints = tmuxctl.display_width(tmuxctl.key_hint(s, split=split))
                want = left + hints + 1 + reserve
                self.assertEqual(tmuxctl.compact_threshold(s, left, split), want)
                text = tmuxctl.status_format(s, "x", split, left)
                self.assertEqual(helpers.status_branches(text)[0], want)
        self.assertEqual(tmuxctl.compact_threshold(s, 0, True)
                         - tmuxctl.compact_threshold(s, 0, False), len(" zoom"))

    def test_threshold_covers_the_widest_card_and_state(self):
        hint_sep = 1
        for steps, hold in ((0, "HOLD all (auto limit reached)"),
                            (12345678901234, "HOLD | auto 12345678901234 left")):
            s = dict(self.SETTINGS, auto_max_steps=steps)
            state = " auto  %s | 59:59" % hold
            for split in (False, True):
                with self.subTest(steps=steps, split=split):
                    hints = tmuxctl.display_width(tmuxctl.key_hint(s, split=split))
                    for name in tmuxctl.SPLIT_TABS:
                        card = " %s: confirm  " % name
                        self.assertGreaterEqual(tmuxctl.compact_threshold(s, 20, split),
                                                20 + len(card) + hints + hint_sep + len(state))
                    self.assertEqual(tmuxctl.display_width(tmuxctl.state_reserve_text(s)),
                                     len(" agent: confirm  ") + len(state))

    def test_waiting_card_renders_the_card_badge(self):
        text = tmuxctl._waiting_card("run")
        self.assertEqual(text.count("#[%s]" % tmuxctl.CARD_STYLE), 1)
        card = text.split("#[%s]" % tmuxctl.CARD_STYLE, 1)[1].rsplit(",", 1)[0]
        self.assertEqual(plain(card.replace("#{%s}" % tmuxctl.STATE_OPTION, "confirm")),
                         tmuxctl.card_badge("run", "confirm"))

    def test_hold_label_variants(self):
        for args, want in (((True, True, True, 3), "HOLD all (auto limit reached)"),
                           ((True, False, False, None), "HOLD all"),
                           ((False, True, True, None), "HOLD"),
                           ((False, False, True, 3), "HOLD | auto 3 left"),
                           ((False, False, False, 0), "auto 0 left"),
                           ((False, False, False, None), "")):
            with self.subTest(args=args):
                self.assertEqual(tmuxctl.hold_label(*args), want)

    def test_menu_chord_and_key_both_show_when_narrow(self):
        for over, want in (({"menu_key": None, "menu_chord": "F6"}, "F6:menu #(x)"),
                           ({"menu_chord": "F6"}, "Ctrl+b: menu | F6:menu #(x)")):
            with self.subTest(over=over):
                text = tmuxctl.status_format(dict(self.SETTINGS, **over), "x")
                self.assertEqual(plain(helpers.status_branches(text)[1]), want)

    def test_full_hints_always_show_without_a_menu_key_or_chord(self):
        s = dict(self.SETTINGS, menu_key=None, menu_chord=None)
        text = tmuxctl.status_format(s, "x", left_width=20)
        self.assertIsNone(helpers.status_branches(text))
        self.assertEqual(plain(text), "Ctrl+b: pause goto interrupt lock help quit #(x)")
        only_menu = {k: None for k in tmuxctl.KEY_NAMES if k not in ("prefix", "menu_key")}
        text = tmuxctl.status_format(dict(self.SETTINGS, **only_menu), "x")
        self.assertIsNone(helpers.status_branches(text))
        self.assertEqual(plain(text), "Ctrl+b: menu #(x)")

    def test_commas_in_key_names_are_escaped_in_the_branches(self):
        text = tmuxctl.status_format(dict(self.SETTINGS, hold_chord="M-,"), "x")
        self.assertEqual(text.count("Alt+#,"), 1)
        self.assertEqual(plain(helpers.status_branches(text)[2]).count("| Alt+,:pause #(x)"), 1)
        self.assertEqual(tmuxctl._branch("a,#{?b,c,d}#[x],e"), "a#,#{?b,c,d}#[x]#,e")

    def test_ui_status_uses_the_status_left_width(self):
        tmux = tmuxctl.Tmux("S1")
        s = dict(self.SETTINGS, label="caf\u00e9 \u65e5\u672c")
        left = tmuxctl.display_width(tmux.status_left(s))
        ui = tmux.ui_commands(s, ["ctl"])
        (right,) = [c[-1] for c in ui if "status-right" in c]
        self.assertEqual(helpers.status_branches(right)[0],
                         tmuxctl.compact_threshold(s, left))
        look = tmux.look_commands(s)
        (length,) = [c[-1] for c in look if "status-left-length" in c]
        self.assertEqual(length, str(left))


class MenuMirrorTest(unittest.TestCase):
    PANES = {"agent": "%3", "run": "%4", "shell": "%5"}

    def entries(self, tmux, **over):
        """Menu entries by label as (letter, command)."""
        argv = tmux.menu_command(dict(defaults(), **over), ["ctl"])
        items = argv[argv.index("-T") + 2:]
        rows = [items[i:i + 3] for i in range(0, len(items), 3)]
        return {r[0][2:].split(" - ")[0]: (r[1], r[2]) for r in rows}

    def binding(self, tmux, key, **over):
        ui = tmux.ui_commands(dict(defaults(), **over), ["ctl"])
        (bind,) = [c for c in ui if c[3:5] == ["bind-key", key]]
        return bind[5:]

    def test_menu_letters_are_the_prefix_keys(self):
        letters = {k: v[0] for k, v in self.entries(tmuxctl.Tmux("S1")).items()}
        self.assertEqual(letters, {
            "Hold next step": "p", "Go to waiting window": "g", "Interrupt step": "i",
            "Hold every step": "", "Auto-start": "", "Auto-end": "", "Auto-reopen": "",
            "Auto-focus": "", "Lock focus": "l", "Shell": "s", "Settings": "", "Help": "h",
            "Quit": "q"})
        for over, want in (({"quit_key": "x"}, "x"), ({"quit_key": "F2"}, ""),
                           ({"quit_key": None, "quit_chord": "F3"}, "")):
            with self.subTest(over=over):
                self.assertEqual(self.entries(tmuxctl.Tmux("S1"), **over)["Quit"][0], want)
        self.assertEqual(self.entries(tmuxctl.Tmux("S1"), hold_key="w")["Hold next step"][0],
                         "w")
        self.assertEqual(tmuxctl.menu_letter(defaults(), "settings"), "")
        self.assertFalse(hasattr(tmuxctl, "MENU_SHORTCUTS"))

    def test_shell_entry_runs_the_shell_key_action(self):
        for panes in (None, self.PANES):
            with self.subTest(split=bool(panes)):
                tmux = tmuxctl.Tmux("S1", panes=panes)
                letter, command = self.entries(tmux)["Shell"]
                self.assertEqual(letter, "s")
                self.assertEqual(shlex.split(command.replace("##", "#")),
                                 self.binding(tmux, "s"))
                self.assertNotIn("Shell", self.entries(tmux, shell="off"))

    def test_zoom_entry_only_in_split_runs_the_zoom_key_action(self):
        self.assertNotIn("Zoom pane", self.entries(tmuxctl.Tmux("S1")))
        tmux = tmuxctl.Tmux("S1", panes=self.PANES)
        letter, command = self.entries(tmux)["Zoom pane"]
        self.assertEqual(letter, "z")
        self.assertEqual(shlex.split(command), self.binding(tmux, "z"))
        self.assertEqual(self.entries(tmux, zoom_key="F9")["Zoom pane"][0], "")
        self.assertNotIn("Zoom pane", self.entries(tmux, menu_items=["quit"]))


class BatchTest(unittest.TestCase):
    def test_batch_joins_commands_of_one_server(self):
        from tmuxctl import Tmux
        tmux = Tmux("S1", "tm")
        self.assertEqual(tmux.batch([tmux.argv("a", "1"), tmux.argv("b")]),
                         ["tm", "-L", "run-pi-S1", "a", "1", ";", "b"])

    def test_batches_split_a_long_plan_in_order(self):
        tmux = tmuxctl.Tmux("s1")
        commands = [tmux.argv("set-option", "x" * 100, str(i)) for i in range(10)]
        self.assertEqual(tmux.batches(commands, limit=100000), [tmux.batch(commands)])
        parts = tmux.batches(commands, limit=500)
        self.assertGreater(len(parts), 1)
        for argv in parts:
            self.assertLessEqual(sum(len(a) + 1 for a in argv), 500)
        rebuilt = [c for argv in parts for c in helpers.split_batch(argv[1:])]
        self.assertEqual(rebuilt, [c[1:] for c in commands])
        self.assertEqual(len(tmux.batches(commands, limit=1)), len(commands))

    def test_default_plan_batches_fit_the_tmux_command_line(self):
        tmux = tmuxctl.Tmux("s1", panes={"agent": "%0", "run": "%1", "shell": "%2"})
        commands = tmux.look_commands(defaults(), xclip=True)
        for argv in tmux.batches(commands):
            self.assertLess(sum(len(a.encode("utf-8")) + 1 for a in argv), 16000)

    def test_batch_rejects_empty_or_foreign_commands(self):
        from tmuxctl import Tmux
        tmux = Tmux("S1", "tm")
        for commands in ([], [["tm", "-L", "other", "a"]], [["a"]]):
            with self.subTest(commands=commands):
                with self.assertRaises(ValueError):
                    tmux.batch(commands)


if __name__ == "__main__":
    unittest.main()
