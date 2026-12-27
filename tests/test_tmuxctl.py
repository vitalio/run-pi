import unittest

import tmuxctl
from config import defaults


class HintLineTest(unittest.TestCase):
    def test_hint_line_shows_limit_only_when_set(self):
        self.assertNotIn("auto-max", tmuxctl.hint_line(defaults()))
        s = defaults()
        s["auto_max_steps"] = 7
        self.assertIn("auto-max: 7 steps", tmuxctl.hint_line(s))


if __name__ == "__main__":
    unittest.main()
