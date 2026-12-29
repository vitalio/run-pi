import json
import unittest

import helpers  # noqa: F401
import protocol


def req(**kw):
    kw.setdefault("action", "run")
    kw.setdefault("token", "t")
    kw.setdefault("script", "echo hi")
    return json.dumps(kw).encode()


class ProtocolTest(unittest.TestCase):
    def test_agent_states_exclude_host_states(self):
        for state in protocol.STATES:
            with self.subTest(state=state):
                raw = json.dumps({"action": "state", "token": "t", "state": state}).encode()
                self.assertEqual(protocol.parse_request(raw, "S")["state"], state)
        self.assertIn("working", protocol.STATES)
        for state in ("running", "confirm", ""):
            with self.subTest(state=state):
                raw = json.dumps({"action": "state", "token": "t", "state": state}).encode()
                with self.assertRaises(protocol.ProtocolError):
                    protocol.parse_request(raw, "S")

    def test_valid_run(self):
        out = protocol.parse_request(req(), "S")
        self.assertEqual((out["script"], out["fix_target"], out["reasoning"]),
                         ("echo hi", None, ""))

    def test_forbidden_fields(self):
        for key in ("sandbox", "workdir", "approve_cmd", "config", "settings"):
            with self.subTest(key=key):
                with self.assertRaises(protocol.ProtocolError):
                    protocol.parse_request(req(**{key: "x"}), "S")

    def test_unknown_action_and_bad_json(self):
        for raw in (req(action="settings"), b"nope", b"[]", req(script=3), req(script=" ")):
            with self.subTest(raw=raw[:20]):
                with self.assertRaises(protocol.ProtocolError):
                    protocol.parse_request(raw, "S")

    def test_fix_target_session_binding(self):
        ok = protocol.parse_request(req(fix_target="S/2"), "S")
        self.assertEqual(ok["fix_target"], "S/2")
        self.assertEqual(protocol.parse_request(req(fix_target="2"), "S")["fix_target"], "S/2")
        for bad in ("other/2", "S/../x", "S/a b"):
            with self.subTest(bad=bad):
                with self.assertRaises(protocol.ProtocolError):
                    protocol.parse_request(req(fix_target=bad), "S")

    def test_size_limits(self):
        big = "x" * (protocol.MAX_SCRIPT_BYTES + 1)
        with self.assertRaises(protocol.ProtocolError):
            protocol.parse_request(req(script=big), "S")
        with self.assertRaises(protocol.ProtocolError):
            protocol.parse_request(b"x" * (protocol.MAX_REQUEST_BYTES + 1), "S")

    def test_reasoning_sanitized_and_capped(self):
        dirty = "a\x1b[31mred\x1b[0m\x07 b\x1b]0;title\x07\x00c\td\n" + "é" * 20000
        out = protocol.parse_request(req(reasoning=dirty), "S")["reasoning"]
        self.assertTrue(out.startswith("ared bc\td\n"))
        self.assertEqual(out.count("\x1b") + out.count("\x07") + out.count("\x00"), 0)
        self.assertLessEqual(len(out.encode()), protocol.MAX_REASONING_BYTES)

    def test_cap_text_marker_within_limit(self):
        out = protocol.cap_text("é" * 100, 50)
        self.assertLessEqual(len(out.encode()), 50)
        self.assertTrue(out.endswith("[output truncated]"))
        self.assertEqual(protocol.cap_text("ok", 50), "ok")

    def test_done_action(self):
        out = protocol.parse_request(
            json.dumps({"action": "done", "token": "t", "note": "n\x1b[1m"}).encode(), "S")
        self.assertEqual((out["note"], out["report"]), ("n", ""))
        with self.assertRaises(protocol.ProtocolError):
            protocol.parse_request(
                json.dumps({"action": "done", "token": "t", "script": "x"}).encode(), "S")


if __name__ == "__main__":
    unittest.main()
