import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest

from helpers import ROOT

HARNESS = os.path.join(ROOT, "tests", "ext_harness.js")
SOURCE = os.path.join(ROOT, "src", "ext", "run_tool.js")


def harness_env(bridge):
    env = {k: v for k, v in os.environ.items() if not k.startswith("RUN_PI_")}
    env["RUN_PI_BRIDGE"] = bridge
    return env


def assistant(*blocks):
    return {"type": "message", "message": {"role": "assistant", "content": list(blocks)}}


def call(call_id):
    return {"type": "toolCall", "id": call_id, "name": "run", "arguments": {}}


def text(value):
    return {"type": "text", "text": value}


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class ExtensionTest(unittest.TestCase):
    TOKEN = "tok-123"

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        sock_path = os.path.join(tmp.name, "s.sock")
        with open(os.path.join(tmp.name, "bridge.json"), "w") as handle:
            json.dump({"socket": sock_path, "session": "S1", "token": cls.TOKEN}, handle)
        replies = [
            {"ok": True, "output": "hello", "prompt": "please continue", "step": "S1/1",
             "outcome": "ok"},
            {"ok": True, "output": "plain", "prompt": None, "step": "S1/2", "outcome": "ok"},
            {"ok": False, "error": "unauthorized"},
        ] + [{"ok": True}] * 8
        server = socket.socket(socket.AF_UNIX)
        server.bind(sock_path)
        server.listen(4)
        server.settimeout(10)
        cls.requests = []

        def serve():
            for reply in replies:
                try:
                    conn, _ = server.accept()
                except OSError:
                    return
                with conn:
                    data = b""
                    while b"\n" not in data:
                        data += conn.recv(65536)
                    cls.requests.append(json.loads(data))
                    conn.sendall(json.dumps(reply).encode() + b"\n")

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        cls.addClassCleanup(server.close)
        branch = [
            {"type": "message", "message": {"role": "user", "content": "go"}},
            assistant({"type": "thinking", "thinking": "SECRET"}, text("Plan A"),
                      text("then B"), call("c1"), text("after"), call("c2")),
        ]
        steps = [
            {"kind": "run", "id": "c1", "params": {"script": "echo 1"}, "branch": branch},
            {"kind": "run", "id": "c2", "params": {"script": "echo 2", "fix_target": "S1/1"},
             "branch": branch},
            {"kind": "run", "id": "c9", "params": {"script": "echo 3"}, "branch": []},
            {"kind": "event", "name": "session_start"},
            {"kind": "event", "name": "turn_start"},
            {"kind": "event", "name": "session_before_compact",
             "event": {"reason": "threshold"}},
            {"kind": "event", "name": "session_before_compact", "event": {"reason": "manual"}},
            {"kind": "event", "name": "session_before_compact",
             "event": {"reason": "overflow"}},
            {"kind": "event", "name": "session_before_compact"},
            {"kind": "end", "messages": [assistant(text("working"), call("x"))["message"]]},
            {"kind": "end", "messages": [assistant(text("[S2] DONE"))["message"]]},
            {"kind": "end", "messages": [assistant(text("All good.\n[S1] DONE: shipped"))["message"]]},
        ]
        env = harness_env(os.path.join(tmp.name, "bridge.json"))
        proc = subprocess.run(["node", HARNESS, json.dumps(steps)], env=env,
                              capture_output=True, text=True, timeout=60)
        thread.join(15)
        assert proc.returncode == 0, proc.stderr
        cls.out = json.loads(proc.stdout)

    def test_tool_registration(self):
        tool = self.out[0]["tool"]
        self.assertEqual((tool["name"], tool["required"]), ("run", ["script"]))
        self.assertEqual(sorted(tool["descriptions"]), ["fix_target", "script"])

    def test_parameter_descriptions_state_field_content(self):
        descriptions = self.out[0]["tool"]["descriptions"]
        expected = {
            "script": ("Bash script text", "executed exactly as given", "no Markdown fences",
                       "with fix_target, Python code that edits `text`"),
            "fix_target": ("<session>/<step>", "for example s1/3", "failed step to repair",
                           "omit otherwise"),
        }
        for field, phrases in expected.items():
            for phrase in phrases:
                with self.subTest(field=field, phrase=phrase):
                    self.assertEqual(descriptions[field].count(phrase), 1)

    def test_parameter_descriptions_carry_no_protocol_rules(self):
        for field, description in self.out[0]["tool"]["descriptions"].items():
            for word in ("DONE", "one call", "per turn", "increment", "Next-Block",
                         "RUN_BLOCK", "RUN_FIX", "slot", "fix chain", "normal steps"):
                with self.subTest(field=field, word=word):
                    self.assertNotIn(word, description)

    def test_reasoning_is_text_before_matching_call(self):
        first = self.requests[0]
        self.assertEqual(first["reasoning"], "Plan A\n\nthen B")
        self.assertNotIn("SECRET", json.dumps(self.requests))
        self.assertEqual(self.requests[1]["reasoning"], "Plan A\n\nthen B\n\nafter")
        self.assertEqual(first["token"], self.TOKEN)
        self.assertNotIn("fix_target", first)
        self.assertEqual(self.requests[1]["fix_target"], "S1/1")

    def test_prompt_is_steered_and_not_in_result(self):
        step = self.out[1]
        self.assertEqual(step["result"]["content"][0]["text"], "hello")
        self.assertNotIn("isError", step["result"])
        self.assertEqual(step["sent"],
                         [{"text": "please continue", "opts": {"deliverAs": "steer"}}])

    def test_no_prompt_sends_nothing(self):
        self.assertEqual(self.out[2]["sent"], [])
        self.assertEqual(self.out[2]["result"]["content"][0]["text"], "plain")

    def test_broker_error_is_short_is_error(self):
        result = self.out[3]["result"]
        self.assertTrue(result["isError"])
        self.assertEqual(result["content"][0]["text"], "run-pi: unauthorized")
        self.assertEqual(self.requests[2]["reasoning"], "")

    def test_done_forwarding(self):
        done = [r for r in self.requests if r["action"] == "done"]
        self.assertEqual(len(done), 1)
        self.assertEqual(done[0]["note"], "shipped")
        self.assertEqual(done[0]["report"], "All good.\n[S1] DONE: shipped")
        self.assertEqual(len(self.requests), 10)

    def test_state_notifications(self):
        states = [r for r in self.requests if r["action"] == "state"]
        self.assertEqual([r["state"] for r in states],
                         ["idle", "working", "reply", "reply", "reply"])
        for req in states:
            self.assertEqual(sorted(req), ["action", "state", "token"])
            self.assertEqual(req["token"], self.TOKEN)
        self.assertEqual(self.requests[-1]["action"], "state")

    def test_session_start_asks_for_a_pending_step(self):
        resume = [r for r in self.requests if r["action"] == "resume"]
        self.assertEqual(resume, [{"action": "resume", "token": self.TOKEN}])
        self.assertEqual(self.out[4]["sent"], [])

    def test_threshold_compaction_is_canceled(self):
        self.assertEqual(self.out[6]["returned"], {"cancel": True})

    def test_manual_and_overflow_compaction_proceed(self):
        for index, reason in ((7, "manual"), (8, "overflow"), (9, None)):
            with self.subTest(reason=reason):
                self.assertNotIn("returned", self.out[index])

    def test_socket_has_no_timeout(self):
        with open(SOURCE, encoding="utf-8") as handle:
            self.assertEqual(handle.read().count("sock.setTimeout(0)"), 1)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class ResumeTest(unittest.TestCase):
    def start_session(self, resume_reply):
        """Fire session_start against a broker stub; return (sent, requests)."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        sock_path = os.path.join(tmp.name, "s.sock")
        bridge = os.path.join(tmp.name, "bridge.json")
        with open(bridge, "w") as handle:
            json.dump({"socket": sock_path, "session": "S1", "token": "t"}, handle)
        server = socket.socket(socket.AF_UNIX)
        self.addCleanup(server.close)
        server.bind(sock_path)
        server.listen(4)
        server.settimeout(10)
        seen = []

        def serve():
            for _ in range(2):
                try:
                    conn, _ = server.accept()
                except OSError:
                    return
                with conn:
                    data = b""
                    while b"\n" not in data:
                        data += conn.recv(65536)
                    req = json.loads(data)
                    seen.append(req)
                    reply = resume_reply if req["action"] == "resume" else {"ok": True}
                    conn.sendall(json.dumps(reply).encode() + b"\n")

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        steps = [{"kind": "event", "name": "session_start"}]
        proc = subprocess.run(["node", HARNESS, json.dumps(steps)], env=harness_env(bridge),
                              capture_output=True, text=True, timeout=60)
        thread.join(15)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        return json.loads(proc.stdout)[1]["sent"], seen

    def test_pending_step_result_is_a_follow_up_message(self):
        sent, seen = self.start_session({"ok": True, "step": "S1/4", "outcome": "ok",
                                         "output": "done", "prompt": "go on"})
        self.assertEqual(sorted(r["action"] for r in seen), ["resume", "state"])
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["opts"], {"deliverAs": "followUp"})
        message = sent[0]["text"]
        self.assertTrue(message.startswith("run-pi: step S1/4 was still waiting"))
        self.assertTrue(message.endswith("outcome: ok.\n\ndone\n\ngo on"))

    def test_empty_output_without_prompt(self):
        sent, _ = self.start_session({"ok": True, "step": "S1/4", "outcome": "not-run",
                                      "output": "", "prompt": None})
        self.assertTrue(sent[0]["text"].endswith("outcome: not-run.\n\n(no output)"))

    def test_no_pending_step_or_error_sends_nothing(self):
        for reply in ({"ok": True, "step": ""}, {"ok": False, "error": "unknown action"}):
            with self.subTest(reply=reply):
                sent, seen = self.start_session(reply)
                self.assertEqual((sent, len(seen)), ([], 2))


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class SocketResolutionTest(unittest.TestCase):
    def run_step(self, socket_value, extra_env=None, rel_server="rw/s.sock"):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for sub in ("ro", "rw"):
            os.mkdir(os.path.join(tmp.name, sub))
        sock_path = os.path.join(tmp.name, rel_server)
        with open(os.path.join(tmp.name, "ro", "bridge.json"), "w") as handle:
            json.dump({"socket": socket_value(tmp.name), "session": "S1", "token": "t"},
                      handle)
        server = socket.socket(socket.AF_UNIX)
        self.addCleanup(server.close)
        server.bind(sock_path)
        server.listen(1)
        server.settimeout(0.05)
        seen = []
        stop = threading.Event()

        def serve():
            while not stop.is_set():
                try:
                    conn, _ = server.accept()
                except socket.timeout:
                    continue
                except OSError:
                    return
                break
            else:
                return
            with conn:
                conn.settimeout(10)
                data = b""
                while b"\n" not in data:
                    data += conn.recv(65536)
                seen.append(json.loads(data))
                conn.sendall(b'{"ok": true, "output": "hi"}\n')

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        env = harness_env(os.path.join(tmp.name, "ro", "bridge.json"))
        env.update(extra_env(tmp.name) if extra_env else {})
        steps = [{"kind": "run", "id": "c", "params": {"script": "x"}, "branch": []}]
        proc = subprocess.run(["node", HARNESS, json.dumps(steps)], env=env,
                              capture_output=True, text=True, timeout=60)
        stop.set()
        thread.join(15)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        return json.loads(proc.stdout)[1]["result"], seen

    def test_relative_socket_resolves_against_bridge_dir(self):
        result, seen = self.run_step(lambda d: "../rw/s.sock")
        self.assertEqual(result["content"][0]["text"], "hi")
        self.assertEqual(len(seen), 1)

    def test_env_socket_wins_over_relative(self):
        result, seen = self.run_step(
            lambda d: "../rw/missing.sock",
            lambda d: {"RUN_PI_SOCKET": os.path.join(d, "rw", "s.sock")})
        self.assertEqual(result["content"][0]["text"], "hi")
        self.assertEqual(len(seen), 1)

    def test_absolute_socket_still_works(self):
        result, seen = self.run_step(lambda d: os.path.join(d, "rw", "s.sock"))
        self.assertEqual(result["content"][0]["text"], "hi")
        self.assertEqual(len(seen), 1)

    def test_unreachable_relative_socket_is_error(self):
        result, seen = self.run_step(lambda d: "../elsewhere/s.sock",
                                     lambda d: {"HARNESS_CONNECT_LIMIT_MS": "300"})
        self.assertTrue(result["isError"])
        self.assertEqual(seen, [])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class ConnectRetryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.sock_path = os.path.join(self.dir, "late.sock")

    def run_call(self, limit_ms, socket_value=None):
        bridge = os.path.join(self.dir, "bridge.json")
        with open(bridge, "w") as handle:
            json.dump({"socket": socket_value or self.sock_path, "session": "S1",
                       "token": "t"}, handle)
        env = harness_env(bridge)
        env["HARNESS_CONNECT_LIMIT_MS"] = str(limit_ms)
        steps = [{"kind": "run", "id": "c", "params": {"script": "x"}, "branch": []}]
        started = time.monotonic()
        proc = subprocess.run(["node", HARNESS, json.dumps(steps)], env=env,
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        return json.loads(proc.stdout)[1]["result"], time.monotonic() - started

    def test_socket_appearing_in_retry_window_succeeds(self):
        seen = []
        server = socket.socket(socket.AF_UNIX)
        self.addCleanup(server.close)

        def serve():
            time.sleep(1.0)
            server.bind(self.sock_path)
            server.listen(1)
            server.settimeout(10)
            try:
                conn, _ = server.accept()
            except OSError:
                return
            with conn:
                data = b""
                while b"\n" not in data:
                    data += conn.recv(65536)
                seen.append(json.loads(data))
                conn.sendall(b'{"ok": true, "output": "late"}\n')

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        result, _ = self.run_call(8000)
        thread.join(15)
        self.assertEqual(result["content"][0]["text"], "late")
        self.assertEqual(len(seen), 1)

    def test_socket_never_appearing_names_errno_and_path(self):
        result, elapsed = self.run_call(600)
        self.assertTrue(result["isError"])
        self.assertEqual(result["content"][0]["text"],
                         "run-pi: cannot reach the broker (ENOENT at %s)" % self.sock_path)
        self.assertGreaterEqual(elapsed, 0.3)

    def test_other_errno_fails_without_retry(self):
        blocker = os.path.join(self.dir, "file")
        with open(blocker, "w"):
            pass
        path = os.path.join(blocker, "s.sock")
        result, elapsed = self.run_call(8000, socket_value=path)
        self.assertTrue(result["isError"])
        self.assertIn("(ENOTDIR at %s)" % path, result["content"][0]["text"])
        self.assertLess(elapsed, 4)


if __name__ == "__main__":
    unittest.main()
