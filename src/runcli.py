"""The only place that invokes the `run` executable."""
import contextlib
import fcntl
import json
import os
import select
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
# Epoch seconds of the last model answer while the agent waits (status clock).
WAIT_NAME = "wait-since"
OPTION_PREFIX = "opt-"
# Focus lock: an `opt-` file (cleared at launch) set while the focus lock is on.
LOCK_NAME = "lock"
# Pause request of the hold key, kept until the end card of the paused step
# waits or that step ends; PAUSE_OWN as content means the request created the
# one-shot hold file, PAUSE_SERVED that an earlier card of the step paused.
PAUSE_NAME = "pause-request"
PAUSE_OWN = "own"
PAUSE_SERVED = "served"
# Settings the session menu may change for the running session only.
SESSION_OPTIONS = ("auto_start", "auto_end_bytes", "auto_reopen", "focus")
# `run --show` scopes: session scopes, then the parts of one step block.
SHOW_SCOPES = ("system", "user", "script", "out")
# Card phase channel of `run` (docs/adr/0003-card-phase.md).
PHASE_ENV = "RUN_BLOCK_PHASE_FD"
PHASE_SCHEMA = 1
PHASES = ("waiting", "running", "done")
MAX_PHASE_LINE = 4096
_STRIP_EXACT = ("RUN_BLOCK_HEADLESS", "RUN_BLOCK_LABEL", PHASE_ENV)
_STRIP_PREFIX = ("RUN_BLOCK_PARENT_",)


class RunError(Exception):
    """A `run` call failed; the message is short and safe to return."""

    def __init__(self, message, code=None, session=None):
        super().__init__(message)
        self.code = code
        self.session = session


class ReopenDeclined(RunError):
    """The operator declined to reopen the completed session."""


class RunCancelled(RunError):
    """The operator cancelled the session start at the START SESSION card."""


def hold_path(hold_dir):
    return os.path.join(hold_dir, HOLD_NAME)


def pause_path(hold_dir):
    return os.path.join(hold_dir, PAUSE_NAME)


@contextlib.contextmanager
def pause_lock(hold_dir):
    """Hold the exclusive lock that serializes pause marker updates.

    The broker and `ctl hold` read and rewrite or remove the marker, and
    apply the matching hint highlight, only under this lock, so one never
    acts on a state the other changed in between. The lock is a `flock` on
    the hold directory itself and leaves no file behind.
    """
    fd = os.open(hold_dir, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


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


def read_lock(hold_dir):
    """Lock file content while the focus lock is on, else None."""
    try:
        with open(os.path.join(hold_dir, OPTION_PREFIX + LOCK_NAME), encoding="ascii") as handle:
            return handle.read().strip() or None
    except (OSError, ValueError):
        return None


def clear_lock(hold_dir):
    try:
        os.unlink(os.path.join(hold_dir, OPTION_PREFIX + LOCK_NAME))
    except FileNotFoundError:
        pass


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


# Process stat probed by `step_interrupt_available`; tests point it elsewhere.
PROC_STAT_PROBE = "/proc/self/stat"


def step_interrupt_available():
    """True when process start times are readable (Linux /proc), so a step can be interrupted.

    Without them `write_step_pid` records nothing and `ctl interrupt` could never
    find the step; the interrupt key, chord, menu entry and hint are hidden then.
    """
    return os.access(PROC_STAT_PROBE, os.R_OK)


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


def wait_path(hold_dir):
    return os.path.join(hold_dir, WAIT_NAME)


def write_wait(hold_dir, since):
    """Record atomically when the model last answered (epoch seconds)."""
    path = wait_path(hold_dir)
    with open(path + ".tmp", "w", encoding="ascii") as handle:
        handle.write("%.3f\n" % since)
    os.replace(path + ".tmp", path)


def read_wait(hold_dir):
    """Epoch seconds of the last model answer while the agent waits, or None."""
    try:
        with open(wait_path(hold_dir), encoding="ascii") as handle:
            return float(handle.read())
    except (OSError, ValueError):
        return None


def clear_wait(hold_dir):
    try:
        os.unlink(wait_path(hold_dir))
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


def parse_phase(line, ref):
    """Return (phase, card) of a phase event for `ref`, or None to ignore it.

    Raises ValueError when the line is not a JSON object.
    """
    doc = json.loads(line.decode("utf-8"))
    if not isinstance(doc, dict):
        raise ValueError("phase event is not an object")
    schema, phase = doc.get("schema"), doc.get("phase")
    if (isinstance(schema, bool) or schema != PHASE_SCHEMA or doc.get("event") != "phase"
            or doc.get("ref") != ref or phase not in PHASES):
        return None
    card = doc.get("card") if phase == "waiting" else None
    return phase, card if isinstance(card, str) else None


def _report_phase(line, ref, on_phase):
    """Report one event line; False when the line is invalid."""
    if len(line) > MAX_PHASE_LINE:
        return False
    try:
        event = parse_phase(line, ref)
    except ValueError:
        return False
    if event:
        on_phase(*event)
    return True


def pump_phases(read_fd, proc, ref, on_phase):
    """Report phase events until EOF, or until `proc` exits and the pipe is empty.

    After an invalid line the rest is drained unread, so `run` never blocks.
    """
    buf, valid = b"", True
    while True:
        ready, _, _ = select.select([read_fd], [], [], 0.2)
        if not ready:
            if proc.poll() is not None:
                return
            continue
        chunk = os.read(read_fd, 65536)
        if not chunk:
            return
        if not valid:
            continue
        *lines, buf = (buf + chunk).split(b"\n")
        valid = all(_report_phase(line, ref, on_phase) for line in lines)
        if not valid or len(buf) > MAX_PHASE_LINE:
            valid, buf = False, b""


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

    def start(self, bundle, stdout=None, prompts=()):
        """Start a session: card on the TTY, document via --json-out.

        A `bundle` of None leaves stdin inherited (the terminal), so `run`
        starts a rule-only session.

        `--confirm` makes the card ask to continue or cancel (cancel: RunCancelled).
        Each text in `prompts` follows as `--prompt TEXT`, in order.
        `stdout` is the stdout of `run` (None: inherited). A failure carries
        the session name in `session` whenever `run` returned one.
        """
        with tempfile.TemporaryDirectory(prefix="run-pi-start-") as tmp:
            path = os.path.join(tmp, "start.json")
            try:
                argv = [self.run_bin, "--start", "--confirm", "--json-out", path]
                for text in prompts:
                    argv += ["--prompt", text]
                subprocess.run(argv, input=bundle, stdout=stdout, env=self.env, text=True)
            except OSError:
                raise RunError("cannot execute run")
            try:
                with open(path, encoding="utf-8") as handle:
                    doc = json.load(handle)
            except (OSError, ValueError):
                raise RunError("session was not started")
        named = doc.get("session") if isinstance(doc, dict) else None
        named = named if isinstance(named, str) and named else None
        if not isinstance(doc, dict) or not doc.get("ok"):
            err = doc.get("error") if isinstance(doc, dict) else None
            if isinstance(err, dict) and err.get("code") == "cancelled":
                raise RunCancelled("session start cancelled", session=named)
            msg = err.get("message") if isinstance(err, dict) else None
            raise RunError("run: %s" % _short(str(msg or "session start failed")),
                           session=named)
        if named is None:
            raise RunError("run returned no session name")
        return named

    def propose(self, session, script, fix_target=None, reasoning_file=None):
        args = ["--propose", "--json", "--session", session, "--transport", "api_tool"]
        if fix_target:
            args += ["--fix-target", fix_target]
        if reasoning_file:
            args += ["--reasoning-file", reasoning_file]
        return self._json(args, stdin=script)

    def execute(self, ref, sha256, json_out, fix=False, on_start=None, on_phase=None):
        """Run the proposed step on the inherited TTY; return the exit code.

        `on_start(pid)` gets the pid of the `run` child before the wait and
        `on_phase(phase, card)` each valid card phase event of `ref`.
        """
        args = (["--fix"] if fix else []) + [
            "--expect-sha256", sha256, "--json-out", json_out, ref]
        return self._wait_phases(args, ref, on_phase, on_start)

    def _wait_phases(self, args, ref, on_phase=None, on_start=None):
        """Run `run ARGS` with the phase pipe; report events while waiting."""
        read_fd, write_fd = os.pipe()
        try:
            try:
                proc = subprocess.Popen([self.run_bin] + args, pass_fds=(write_fd,),
                                        env=dict(self.env, **{PHASE_ENV: str(write_fd)}))
            except OSError:
                raise RunError("cannot execute run")
            finally:
                os.close(write_fd)
            with proc:
                if on_start:
                    on_start(proc.pid)
                pump_phases(read_fd, proc, ref, on_phase or (lambda phase, card: None))
                return proc.wait()
        finally:
            os.close(read_fd)

    def reopen(self, session, on_phase=None):
        """Reopen a completed or archived session on the inherited TTY.

        `on_phase(phase, card)` gets each valid card phase event of `session`.

        Returns normally on `reopened`; raises ReopenDeclined when declined and
        RunError for any other outcome.
        """
        with tempfile.TemporaryDirectory(prefix="run-pi-reopen-") as tmp:
            path = os.path.join(tmp, "reopen.json")
            self._wait_phases(["--reopen", session, "--json-out", path], session, on_phase)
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
