import contextlib
import io
import os
import re
import sys
import tempfile
import unittest
import unittest.util
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for path in (ROOT, os.path.join(ROOT, "src")):
    if path not in sys.path:
        sys.path.insert(0, path)

unittest.case.safe_repr = lambda obj, short=True: unittest.util.safe_repr(obj, short=short)

import cli  # noqa: E402
import runcli  # noqa: E402

# The step start time (step-pid, ctl interrupt) is read from Linux /proc.
requires_proc = unittest.skipUnless(os.path.isdir("/proc/self"),
                                    "needs the Linux /proc process stat")
# Step interrupt is available by default on every system (macOS has no /proc);
# `interrupt_capability` switches it for one test.
runcli.PROC_STAT_PROBE = os.path.abspath(__file__)


def interrupt_capability(available):
    """Patch the probe of `runcli.step_interrupt_available` to a readable or missing file."""
    probe = (os.path.abspath(__file__) if available
             else os.path.join(ROOT, "missing-proc", "self", "stat"))
    return mock.patch.object(runcli, "PROC_STAT_PROBE", probe)


def run_cli(argv, env=None, stdin=None):
    """Run cli.main in-process; return (code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv, env or {}, io.StringIO("") if stdin is None else stdin)
    return code, out.getvalue(), err.getvalue()


class TmpDirCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def write_config(self, text, name="config"):
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path


FAKE_RUN = '''#!%(py)s
import json, os, sys, time
a = sys.argv[1:]
mode = os.environ.get("FAKE_RUN_MODE", "accept")
hold = os.environ.get("RUN_BLOCK_AUTO_CONFIRM_HOLD_FILE")
entry = {"args": a, "hold_exists": bool(hold and os.path.exists(hold)),
         "env": {k: v for k, v in os.environ.items() if k.startswith("RUN_BLOCK_")},
         "pid": os.getpid()}
step_pid = os.path.join(os.path.dirname(hold), "step-pid") if hold else None
if step_pid and os.environ.get("FAKE_RUN_STEP_PID") and "--expect-sha256" in a:
    for _ in range(500):
        if os.path.exists(step_pid):
            break
        time.sleep(0.01)
    entry["step_pid"] = open(step_pid).read() if os.path.exists(step_pid) else None
if "--reasoning-file" in a:
    with open(a[a.index("--reasoning-file") + 1]) as f:
        entry["reasoning"] = f.read()
if "--propose" in a or ("--start" in a and not os.environ.get("FAKE_RUN_TTY")):
    entry["stdin"] = sys.stdin.read()
with open(os.environ["FAKE_RUN_LOG"], "a") as f:
    f.write(json.dumps(entry) + "\\n")
phase_fd = os.environ.get("RUN_BLOCK_PHASE_FD")
if phase_fd and ("--expect-sha256" in a or "--reopen" in a):
    ref = a[a.index("--reopen") + 1] if "--reopen" in a else a[-1]
    time.sleep(float(os.environ.get("FAKE_RUN_SLEEP", "0")))
    for item in json.loads(os.environ.get("FAKE_RUN_PHASES", "[]")):
        line = item if isinstance(item, str) else json.dumps(
            dict({"schema": 1, "event": "phase", "ref": ref}, **item))
        os.write(int(phase_fd), (line + "\\n").encode())
def out(doc):
    print(json.dumps(dict(doc, schema=1)))
reopened = os.environ["FAKE_RUN_LOG"] + ".reopened"
if "--reopen" in a:
    if os.environ.get("FAKE_RUN_REOPEN_DECLINE"):
        doc = {"ok": False, "error": {"code": "declined", "message": "declined"}}
    else:
        open(reopened, "w").close()
        doc = {"ok": True, "reopened": a[a.index("--reopen") + 1]}
    with open(a[a.index("--json-out") + 1], "w") as f:
        json.dump(dict(doc, schema=1), f)
    sys.exit(0 if doc["ok"] else 2)
if "--propose" in a and os.environ.get("FAKE_RUN_COMPLETED") and not os.path.exists(reopened):
    out({"ok": False, "error": {"code": "session_completed", "message": "session is completed"}})
    sys.exit(2)
if "--propose" in a:
    fix = "--fix-target" in a
    default = a[a.index("--session") + 1] + ("/3_1" if fix else "/3")
    out({"ok": True, "step": os.environ.get("FAKE_RUN_PROPOSE_STEP", default),
         "proposed_sha256": "abc123", "plan": "", "findings": []})
elif "--reject" in a:
    out({"ok": True, "tool_result": "[%%s] NOT RUN: rejected" %% a[a.index("--reject") + 1]})
elif "--done" in a:
    out({"ok": True})
elif "--start" in a:
    path = a[a.index("--json-out") + 1]
    if os.environ.get("FAKE_RUN_START_STDOUT"):
        print(os.environ["FAKE_RUN_START_STDOUT"], flush=True)
    if os.environ.get("FAKE_RUN_START_CANCEL"):
        with open(path, "w") as f:
            json.dump({"ok": False, "error": {"code": "cancelled", "message": "cancelled"},
                       "session": "C1"}, f)
        sys.exit(130)
    if os.environ.get("FAKE_RUN_START_FAIL"):
        doc = {"ok": False, "error": {"message": "start refused"}}
        if os.environ.get("FAKE_RUN_START_FAIL_SESSION"):
            doc["session"] = os.environ["FAKE_RUN_START_FAIL_SESSION"]
    else:
        doc = {"ok": True, "session": os.environ.get("FAKE_RUN_START_SESSION", "NEW1")}
    if not os.environ.get("FAKE_RUN_START_ABORT"):
        with open(path, "w") as f:
            json.dump(doc, f)
elif "--show" in a:
    if "--transport" in a and "--system" not in a:
        print("run: --transport requires --system", file=sys.stderr)
        sys.exit(2)
    if os.environ.get("FAKE_RUN_MISSING") == a[a.index("--show") + 1]:
        print("run: no such session", file=sys.stderr)
        sys.exit(1)
    if "--json" in a:
        out({"ok": True, "session": a[a.index("--show") + 1],
             "steps": json.loads(os.environ.get("FAKE_RUN_STEPS", "[]"))})
    elif "--script" in a or "--out" in a:
        texts = json.loads(os.environ.get("FAKE_RUN_STEP_TEXT", "{}"))
        key = a[a.index("--show") + 1] + ("/script" if "--script" in a else "/out")
        if key not in texts:
            print("run: block " + key.rsplit("/", 1)[0] + " not found", file=sys.stderr)
            sys.exit(1)
        sys.stdout.write(texts[key])
    else:
        print(os.environ.get("FAKE_RUN_SHOW_TEXT", "text"))
elif "--json-out" in a:
    path = a[a.index("--json-out") + 1]
    if mode == "missing":
        sys.exit(1)
    if mode == "holdkey":
        open(hold, "a").close()
    doc = {"ok": True, "outcome": "ok", "output": "hello", "prompt": None}
    if "FAKE_RUN_DOC_STEP" in os.environ:
        doc["step"] = os.environ["FAKE_RUN_DOC_STEP"]
        doc["output"] = "result of " + doc["step"]
    if mode == "prompt":
        doc["prompt"] = "please continue"
    elif mode == "reject":
        doc.update(outcome="not-run", output="[S/3] NOT RUN: rejected by user")
    elif mode == "abort":
        doc.update(outcome="aborted", output="[S/3] NOT RUN: aborted")
    elif mode == "big":
        doc["output"] = "x" * 5000
    elif mode == "interrupted":
        doc.update(outcome="interrupted", output="partial\\n")
    with open(path, "w") as f:
        json.dump(doc, f)
    if mode == "interrupted":
        sys.exit(130)
'''


def make_fake_run(directory):
    """Write an executable fake `run`; return its path."""
    path = os.path.join(directory, "run")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(FAKE_RUN % {"py": sys.executable})
    os.chmod(path, 0o755)
    return path


def split_batch(argv):
    """Split a logged tmux argv `-L NAME CMD ; CMD ...` into one argv per command.

    The start chain (`start-server ; ... ; new-session`) stays one entry: it
    is a single command of the launch plan, unlike a `Tmux.batch` invocation.
    """
    head, rest = argv[:2], argv[2:]
    if ";" not in rest or rest[:1] == ["start-server"]:
        return [argv]
    out, cur = [], []
    for arg in rest:
        if arg == ";":
            out.append(head + cur)
            cur = []
        else:
            cur.append(arg)
    return out + [head + cur]


def resolve_conditions(text, conditions, truth):
    """Resolve each `#{?COND,on,off}` of `conditions` as tmux does for one truth value."""
    for cond in conditions:
        branch = re.compile(r"#\{\?%s,([^,{}]*),([^,{}]*)\}" % re.escape(cond))
        text = branch.sub(lambda m: m.group(1 if truth else 2), text)
    return text


COMPACT_STATUS_RE = re.compile(r"#\{\?#\{e\|<:#\{client_width\},(\d+)\},")


def status_branches(text):
    """(threshold, narrow text, wide text) of a compact status line, else None.

    The branches of the client width conditional are split at top-level commas
    and unescaped (`#,` is a comma), each kept between the surrounding text.
    """
    match = COMPACT_STATUS_RE.search(text)
    if not match:
        return None
    parts, depth, start, i = [], 0, match.end(), match.end()
    while True:
        if text.startswith("#{", i) or text.startswith("#,", i):
            depth += text[i + 1] == "{"
            i += 2
            continue
        if text[i] == "}":
            if not depth:
                parts.append(text[start:i])
                break
            depth -= 1
        elif text[i] == "," and not depth:
            parts.append(text[start:i])
            start = i + 1
        i += 1
    head, tail = text[:match.start()], text[i + 1:]
    narrow, wide = (head + p.replace("#,", ",") + tail for p in parts)
    return int(match.group(1)), narrow, wide


def wide_status(text):
    """Status line text as a client at least as wide as the compact threshold shows it."""
    branches = status_branches(text)
    return text if branches is None else branches[2]


def make_stub_tmux(tmp, windows="", tty=""):
    """Executable that appends its argv as a JSON line to `<tmp>/tmux.log`.

    `windows` is printed for list-windows or list-panes and `tty` for display-message -p.
    """
    path = os.path.join(tmp, "tmux-stub")
    with open(path, "w") as handle:
        handle.write("#!%s\nimport json, os, sys\n"
                     "with open(%r, 'a') as f:\n    f.write(json.dumps(sys.argv[1:]) + '\\n')\n"
                     "if 'list-windows' in sys.argv or 'list-panes' in sys.argv:\n"
                     "    sys.stdout.write(%r)\n"
                     "if 'display-message' in sys.argv:\n    print(%r)\n"
                     % (sys.executable, os.path.join(tmp, "tmux.log"), windows, tty))
    os.chmod(path, 0o755)
    return path
