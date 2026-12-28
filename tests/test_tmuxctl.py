import json
import os
import io
import pty
import re
import unittest

import ctl
import helpers
import tmuxctl
from config import DEFAULT_AUTO_END_BYTES, defaults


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
                         ["-L", "run-pi-S1", "select-window", "-t", "run-pi-S1:run"])

    def test_goto_without_waiting_window_does_nothing(self):
        self.assertIsNone(self.goto("agent\t\nrun\trunning\n"))
        self.assertEqual([c[2] for c in self.calls()], ["list-windows"])

    def test_ctl_goto_command(self):
        stub = helpers.make_stub_tmux(self.tmp, "agent\treply\nrun\t\n")
        out = io.StringIO()
        self.assertEqual(ctl.ctl_main(["-s", "S1", "goto", "--tmux", stub], {}, out), 0)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(self.calls()[-1][2:], ["select-window", "-t", "run-pi-S1:agent"])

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
        self.assertIn("#{@runpi_state}", tmuxctl.STATE_LINE)
        self.assertTrue(tmuxctl.TAB_FORMAT.startswith(" [#I] #W"))

    def test_key_hint_words(self):
        s = defaults()
        self.assertEqual(tmuxctl.key_hint(s), "Ctrl+b, then p(ause) Tab:goto h(elp) m(enu) q(uit)")
        self.assertEqual(tmuxctl.key_hint(dict(s, hold_key="x", menu_chord="F6"), "<%s>", "[%s]"),
                         "[Ctrl+b], then <x>:pause <Tab>:goto <h>(elp) <m>(enu) <q>(uit) | F6:menu")


PREFIX_BRANCH = re.compile(r"#\{\?client_prefix,([^,{}]*),([^,{}]*)\}")


def render(text, prefix):
    """Resolve the client_prefix conditionals as tmux does for one client state."""
    return PREFIX_BRANCH.sub(lambda m: m.group(1 if prefix else 2), text)


class StatusFormatTest(unittest.TestCase):
    STATE = " #(x)"

    def test_normal_format_is_plain_text(self):
        text = render(tmuxctl.status_format(defaults(), "x"), False)
        self.assertEqual(text, "Ctrl+b, then p(ause) Tab:goto h(elp) m(enu) q(uit)" + self.STATE)

    def test_prefix_held_format_highlights_prefix_and_keys(self):
        text = render(tmuxctl.status_format(dict(defaults(), quit_chord="F12"), "x"), True)
        key = "#[%s]%%s#[default]" % tmuxctl.PREFIX_KEY_STYLE
        self.assertEqual(text, "#[%s] Ctrl+b #[default], then " % tmuxctl.PREFIX_NAME_STYLE
                         + "%s(ause) %s:goto %s(elp) %s(enu) %s(uit) | F12:quit" % (
                             key % "p", key % "Tab", key % "h", key % "m", key % "q")
                         + self.STATE)

    def test_format_without_keys_is_only_the_live_state(self):
        keys = {k: None for k in tmuxctl.KEY_NAMES}
        self.assertEqual(tmuxctl.status_format(dict(defaults(), **keys), "x"), "#(x)")

    def test_launch_format_has_no_approval_settings(self):
        s = dict(defaults(), auto_start="clean", auto_max_steps=3)
        for prefix in (False, True):
            with self.subTest(prefix=prefix):
                self.assertNotIn("auto-", render(tmuxctl.status_format(s, "x"), prefix))

    def test_status_flags_carry_launch_values(self):
        s = dict(defaults(), auto_start="clean", auto_end_bytes=500, auto_max_steps=3)
        self.assertEqual(tmuxctl.status_flags(s),
                         ["--auto-start", "clean", "--auto-end-bytes", "500",
                          "--auto-reopen", "off", "--auto-max-steps", "3"])

    def test_prefix_held_bar_is_lighter(self):
        style = tmuxctl.STATUS_STYLE
        self.assertIn("bg=%s" % tmuxctl.BAR_BG, render(style, False))
        self.assertIn("bg=%s" % tmuxctl.PREFIX_BAR_BG, render(style, True))
        self.assertNotEqual(tmuxctl.BAR_BG, tmuxctl.PREFIX_BAR_BG)

    def test_styles_use_the_dracula_palette(self):
        style = tmuxctl.STATUS_STYLE
        self.assertEqual(render(style, False), "fg=#f8f8f2,bg=#282a36")
        self.assertEqual(render(style, True), "fg=#f8f8f2,bg=#343746")
        self.assertEqual(tmuxctl.TAB_STYLE, "fg=#f8f8f2,bg=#44475a")
        self.assertEqual(tmuxctl.CURRENT_TAB_STYLE, "fg=#282a36,bg=#bd93f9,bold")
        self.assertEqual(tmuxctl.PREFIX_NAME_STYLE, "fg=#282a36 bg=#50fa7b bold")
        self.assertEqual(tmuxctl.PREFIX_KEY_STYLE, "fg=#8be9fd bold underscore")
        self.assertEqual(tmuxctl.AUTO_STYLE, "fg=#282a36,bg=#ffb86c,bold")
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


if __name__ == "__main__":
    unittest.main()
