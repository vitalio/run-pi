"""Replay the finished steps of a bound session in the run window as plain text."""
import re
import sys

from runcli import RunError  # build: local
from scriptview import print_script  # build: local

# Outcomes of steps that have not run yet; every other step is finished.
PENDING_OUTCOMES = ("proposed",)
STEP_NAME_RE = re.compile(r"(\d+)(?:_(\d+))?")


def step_key(step):
    """Sort key for step names such as `3` and its fix `3_1`; others sort last."""
    match = STEP_NAME_RE.fullmatch(step)
    if not match:
        return (1, 0, 0)
    return (0, int(match.group(1)), int(match.group(2) or 0))


def _named(steps):
    """Entries that are dicts with a non-empty step name."""
    return [entry for entry in steps
            if isinstance(entry, dict) and isinstance(entry.get("step"), str)
            and entry["step"]]


def finished_steps(steps):
    """Return the finished entries with a step name, in step order."""
    done = [entry for entry in _named(steps)
            if entry.get("outcome") not in PENDING_OUTCOMES]
    return sorted(done, key=lambda entry: step_key(entry["step"]))


def pending_step(steps):
    """Return the last step in step order when it still waits to run, else None.

    A session stopped on a step card leaves its last step proposed; an older
    proposed step followed by finished ones is never offered again.
    """
    named = _named(steps)
    if not named:
        return None
    last = max(named, key=lambda entry: step_key(entry["step"]))
    return last if last.get("outcome") in PENDING_OUTCOMES else None


def _step_part(cli, ref, part):
    """Return (text, None), or (None, reason) when the artifact cannot be read."""
    try:
        return cli.show(ref, part), None
    except RunError as exc:
        return None, str(exc)


def replay_log(cli, session, stream=None, err=None, env=None, width=None):
    """Print each finished step: script, captured output, and status line.

    Returns the number of replayed steps. A failed step listing prints a
    warning on `err`; a missing script or output prints a note and the replay
    goes on with the next part.
    """
    stream = sys.stdout if stream is None else stream
    err = sys.stderr if err is None else err
    try:
        steps = finished_steps(cli.steps(session))
    except RunError as exc:
        err.write("run-pi: warning: cannot replay the session log: %s\n" % exc)
        err.flush()
        return 0
    for entry in steps:
        ref = "%s/%s" % (session, entry["step"])
        script, reason = _step_part(cli, ref, "script")
        if script is None:
            stream.write("[%s] script not available: %s\n" % (ref, reason))
        else:
            print_script(script, ref, python=bool(entry.get("fix_target")),
                         stream=stream, env=env, width=width)
        output, reason = _step_part(cli, ref, "out")
        if output is None:
            stream.write("[%s] output not available: %s\n" % (ref, reason))
        elif output:
            stream.write(output if output.endswith("\n") else output + "\n")
        status = entry.get("status") or entry.get("outcome")
        if status:
            stream.write("[%s] %s\n" % (ref, status))
    stream.flush()
    return len(steps)
