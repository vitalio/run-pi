import json
import os
import io
import pty
import unittest

import ctl
import helpers
import tmuxctl
from config import DEFAULT_AUTO_END_BYTES, defaults


class HintLineTest(unittest.TestCase):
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
        self.assertEqual(tmuxctl.key_hint(s), "Ctrl+b, then pause Tab:goto help menu quit")
        self.assertEqual(tmuxctl.key_hint(dict(s, hold_key="x"), "<%s>"),
                         "Ctrl+b, then <x>:pause <Tab>:goto <h>elp <m>enu <q>uit")


if __name__ == "__main__":
    unittest.main()
