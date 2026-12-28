"""The only place that invokes the `run` executable."""
import json
import os
import subprocess
import tempfile

from config import parse_value, ConfigError  # build: local

HOLD_NAME = "hold"
STICKY_NAME = "sticky"
LIMIT_NAME = "sticky-limit"
AUTO_NAME = "auto-count"
DONE_NAME = "completed"
# Pid and start time of the `run` child of the running step (host-only).
STEP_PID_NAME = "step-pid"
OPTION_PREFIX = "opt-"
# Settings the session menu may change for the running session only.
SESSION_OPTIONS = ("auto_start", "auto_end_bytes", "auto_reopen", "focus")
# `run --show` scopes: session scopes, then the parts of one step block.
SHOW_SCOPES = ("system", "user", "script", "out")
_STRIP_EXACT = ("RUN_BLOCK_HEADLESS", "RUN_BLOCK_LABEL")
_STRIP_PREFIX = ("RUN_BLOCK_PARENT_",)


class RunError(Exception):
    """A `run` call failed; the message is short and safe to return."""

    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


class ReopenDeclined(RunError):
    """The operator declined to reopen the completed session."""


class RunCancelled(RunError):
    """The operator cancelled the session start at the START SESSION card."""


def hold_path(hold_dir):
    return os.path.join(hold_dir, HOLD_NAME)


def sticky_path(hold_dir):
    return os.path.join(hold_dir, STICKY_NAME)


def limit_path(hold_dir):
    """Marker next to the sticky flag: the step limit switched it on."""
    return os.path.join(hold_dir, LIMIT_NAME)


def read_auto(hold_dir):
    """Return (count, limit) of the auto-confirm step counter, or None."""
    try:
        with open(os.path.join(hold_dir, AUTO_NAME), encoding="ascii") as handle:
            count, limit = (int(x) for x in handle.read().split())
    except (OSError, ValueError):
        return None
    return count, limit


def touch(path):
    """Create an empty marker file (idempotent)."""
    with open(path, "a"):
        pass


def write_auto(hold_dir, count, limit):
    path = os.path.join(hold_dir, AUTO_NAME)
    with open(path + ".tmp", "w", encoding="ascii") as handle:
        handle.write("%d %d\n" % (count, limit))
    os.replace(path + ".tmp", path)


def clear_auto(hold_dir):
    for path in (os.path.join(hold_dir, AUTO_NAME), limit_path(hold_dir)):
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass


def write_option(hold_dir, key, value):
    """Store a per-session override of a setting in the host-only state dir."""
    path = os.path.join(hold_dir, OPTION_PREFIX + key)
    with open(path + ".tmp", "w", encoding="ascii") as handle:
        handle.write(str(value))
    os.replace(path + ".tmp", path)


def clear_options(hold_dir):
    """Remove all per-session overrides so the flags and config apply again."""
    try:
        names = os.listdir(hold_dir)
    except FileNotFoundError:
        return
    for name in names:
        if name.startswith(OPTION_PREFIX):
            try:
                os.unlink(os.path.join(hold_dir, name))
            except FileNotFoundError:
                pass


def effective_settings(settings, hold_dir):
    """Settings with the per-session overrides applied (invalid ones ignored)."""
    out = dict(settings)
    for key in SESSION_OPTIONS if hold_dir else ():
        try:
            with open(os.path.join(hold_dir, OPTION_PREFIX + key), encoding="ascii") as handle:
                out[key] = parse_value(key, handle.read())
        except (OSError, ValueError, ConfigError):
            pass
    return out


def step_pid_path(hold_dir):
    return os.path.join(hold_dir, STEP_PID_NAME)


def process_start_time(pid):
    """Start time of a process (field 22 of /proc/<pid>/stat), or None when gone."""
    try:
        with open("/proc/%d/stat" % pid, encoding="ascii", errors="replace") as handle:
            data = handle.read()
    except (OSError, ValueError):
        return None
    # The command name (field 2) may contain spaces and parentheses; the
    # fields after its last `)` start with field 3.
    fields = data.rpartition(")")[2].split()
    try:
        return int(fields[22 - 3])
    except (IndexError, ValueError):
        return None


def write_step_pid(hold_dir, pid):
    """Record the running step's `run` child atomically; False when its start time is unknown."""
    start = process_start_time(pid)
    if start is None:
        return False
    path = step_pid_path(hold_dir)
    with open(path + ".tmp", "w", encoding="ascii") as handle:
        handle.write("%d %d\n" % (pid, start))
    os.replace(path + ".tmp", path)
    return True


def read_step_pid(hold_dir):
    """Return (pid, start time) of the running step's `run` child, or None."""
    try:
        with open(step_pid_path(hold_dir), encoding="ascii") as handle:
            pid, start = (int(x) for x in handle.read().split())
    except (OSError, ValueError):
        return None
    return (pid, start) if pid > 0 else None


def clear_step_pid(hold_dir):
    try:
        os.unlink(step_pid_path(hold_dir))
    except FileNotFoundError:
        pass


def done_path(work_dir):
    """Marker the broker writes once the session was closed with DONE."""
    return os.path.join(work_dir, DONE_NAME)


def build_env(base, settings, hold_file=None, card_frame=False):
    """Return the environment for every `run` call (settings win over files).

    `card_frame` exports the `card_frame` setting as RUN_BLOCK_CARD_FRAME (only
    the run pane of the split layout); one already present in `base` always
    passes through unchanged and wins.
    """
    env = {k: v for k, v in base.items()
           if k not in _STRIP_EXACT and not k.startswith(_STRIP_PREFIX)}
    env.update({
        "RUN_BLOCK_AUTO_CONFIRM_START": settings["auto_start"],
        "RUN_BLOCK_AUTO_CONFIRM_ALLOW": ",".join(settings["auto_allow"]),
        "RUN_BLOCK_AUTO_CONFIRM_END_BYTES": str(settings["auto_end_bytes"]),
        "RUN_BLOCK_AUTO_CONFIRM_REOPEN": settings["auto_reopen"],
        "RUN_BLOCK_LARGE_OUTPUT_BYTES": str(settings["large_output_bytes"]),
        "RUN_BLOCK_HANDOFF": "tool",
    })
    if card_frame:
        env.setdefault("RUN_BLOCK_CARD_FRAME", settings["card_frame"])
    env.pop("RUN_BLOCK_AUTO_CONFIRM_HOLD_FILE", None)
    if hold_file:
        env["RUN_BLOCK_AUTO_CONFIRM_HOLD_FILE"] = hold_file
    return env


def _short(text):
    line = (text.strip().splitlines() or [""])[0]
    return line[:200]


class RunCli:
    def __init__(self, settings, base_env, hold_file=None, run_bin="run", timeout=120,
                 card_frame=False):
        self.hold_file = hold_file
        self.card_frame = card_frame
        self.run_bin = run_bin
        self.timeout = timeout
        self.settings = settings
        self.base_env = base_env

    @property
    def env(self):
        """Environment for `run`, rebuilt per call so menu changes apply to the next step."""
        hold_dir = os.path.dirname(self.hold_file) if self.hold_file else None
        return build_env(self.base_env, effective_settings(self.settings, hold_dir),
                         self.hold_file, self.card_frame)

    def _exec(self, args, stdin=None):
        try:
            proc = subprocess.run([self.run_bin] + args, input=stdin, env=self.env,
                                  capture_output=True, text=True, timeout=self.timeout)
        except OSError:
            raise RunError("cannot execute run")
        except subprocess.TimeoutExpired:
            raise RunError("run timed out")
        return proc

    def _json(self, args, stdin=None):
        proc = self._exec(args, stdin)
        try:
            doc = json.loads(proc.stdout)
        except ValueError:
            raise RunError("run failed: %s" % (_short(proc.stderr) or "invalid output"))
        if not isinstance(doc, dict):
            raise RunError("run returned an unexpected document")
        if not doc.get("ok"):
            err = doc.get("error")
            msg = err.get("message") if isinstance(err, dict) else None
            code = err.get("code") if isinstance(err, dict) else None
            raise RunError("run: %s" % _short(str(msg or "failed")), code)
        return doc

    def _text(self, args):
        proc = self._exec(args)
        if proc.returncode != 0:
            raise RunError("run failed: %s" % (_short(proc.stderr) or proc.returncode))
        return proc.stdout

    def start(self, bundle):
        """Start a session: card on the TTY, document via --json-out.

        A `bundle` of None leaves stdin inherited (the terminal), so `run`
        starts a rule-only session.

        `--confirm` makes the card ask to continue or cancel (cancel: RunCancelled).
        """
        with tempfile.TemporaryDirectory(prefix="run-pi-start-") as tmp:
            path = os.path.join(tmp, "start.json")
            try:
                subprocess.run([self.run_bin, "--start", "--confirm", "--json-out", path],
                               input=bundle, env=self.env, text=True)
            except OSError:
                raise RunError("cannot execute run")
            try:
                with open(path, encoding="utf-8") as handle:
                    doc = json.load(handle)
            except (OSError, ValueError):
                raise RunError("session was not started")
        if not isinstance(doc, dict) or not doc.get("ok"):
            err = doc.get("error") if isinstance(doc, dict) else None
            if isinstance(err, dict) and err.get("code") == "cancelled":
                raise RunCancelled("session start cancelled")
            msg = err.get("message") if isinstance(err, dict) else None
            raise RunError("run: %s" % _short(str(msg or "session start failed")))
        session = doc.get("session")
        if not isinstance(session, str) or not session:
            raise RunError("run returned no session name")
        return session

    def propose(self, session, script, fix_target=None, reasoning_file=None):
        args = ["--propose", "--json", "--session", session, "--transport", "api_tool"]
        if fix_target:
            args += ["--fix-target", fix_target]
        if reasoning_file:
            args += ["--reasoning-file", reasoning_file]
        return self._json(args, stdin=script)

    def execute(self, ref, sha256, json_out, fix=False, on_start=None):
        """Run the proposed step on the inherited TTY; return the exit code.

        `on_start(pid)` gets the pid of the `run` child before the wait.
        """
        args = (["--fix"] if fix else []) + [
            "--expect-sha256", sha256, "--json-out", json_out, ref]
        try:
            proc = subprocess.Popen([self.run_bin] + args, env=self.env)
        except OSError:
            raise RunError("cannot execute run")
        with proc:
            if on_start:
                on_start(proc.pid)
            return proc.wait()

    def reopen(self, session):
        """Reopen a completed or archived session on the inherited TTY.

        Returns normally on `reopened`; raises ReopenDeclined when declined and
        RunError for any other outcome.
        """
        with tempfile.TemporaryDirectory(prefix="run-pi-reopen-") as tmp:
            path = os.path.join(tmp, "reopen.json")
            try:
                subprocess.run([self.run_bin, "--reopen", session, "--json-out", path],
                               env=self.env)
            except OSError:
                raise RunError("cannot execute run")
            try:
                with open(path, encoding="utf-8") as handle:
                    doc = json.load(handle)
            except (OSError, ValueError):
                raise RunError("session was not reopened")
        if isinstance(doc, dict) and doc.get("ok"):
            return
        err = doc.get("error") if isinstance(doc, dict) else None
        code = err.get("code") if isinstance(err, dict) else None
        if code == "declined":
            raise ReopenDeclined("session reopen declined", code)
        msg = err.get("message") if isinstance(err, dict) else None
        raise RunError("run: %s" % _short(str(msg or "reopen failed")), code)

    def reject(self, ref, note):
        return self._json(["--reject", ref, "-m", note, "--json"])

    def done(self, session, note, report_file=None):
        args = ["--done", session, "--json", "--no-archive", "-m", note]
        if report_file:
            args += ["--report-file", report_file]
        return self._json(args)

    def show(self, target, scope):
        """Return the raw text of `run --show TARGET --SCOPE`.

        'system' and 'user' take a session and return its [system] or [user]
        scope; 'script' and 'out' take a step ref and return only that
        block's script or captured output.
        """
        if scope not in SHOW_SCOPES:
            raise RunError("invalid scope")
        args = ["--show", target, "--" + scope]
        if scope == "system":
            args += ["--transport", "api_tool"]
        return self._text(args)

    def steps(self, session):
        """Return the step entries (dicts) of `run --show SESSION --json`."""
        steps = self._json(["--show", session, "--json"]).get("steps")
        if not isinstance(steps, list):
            raise RunError("run returned no step list")
        return steps

    def clean(self, session):
        self._text(["--clean", session])
