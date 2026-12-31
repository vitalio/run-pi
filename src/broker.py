"""Unix-socket broker: authenticates requests and drives the step flow."""
import hmac
import json
import os
import shutil
import socket
import struct
import sys
import tempfile
import threading
import time

from protocol import MAX_REQUEST_BYTES, ProtocolError  # build: local
from protocol import cap_text, parse_request  # build: local
from runcli import ReopenDeclined, RunError, done_path, sticky_path  # build: local
from runcli import PAUSE_SERVED, pause_lock, pause_path  # build: local
from runcli import effective_settings, read_lock  # build: local
from runcli import clear_step_pid, write_step_pid  # build: local
from runcli import clear_wait, write_wait  # build: local
from runcli import clear_auto, limit_path, read_auto, touch, write_auto  # build: local
from replay import pending_step  # build: local
from scriptview import print_script  # build: local
from tmuxctl import WINDOW_PI, WINDOW_RUN  # build: local

READ_TIMEOUT = 10.0
BELL_KEYS = {"confirm": "bell_confirm", "reply": "bell_reply"}
NOT_RUN_NOTE = "run exited without a result"
NOTHING_PENDING = {"ok": True, "step": ""}
# Seconds without any phase event before a `run` without the phase channel
# is assumed (docs/adr/0003-card-phase.md).
PHASE_GRACE = 1.5


# Linux `struct ucred`: pid, uid, gid.
UCRED_FORMAT = "3i"
# macOS <sys/un.h> and <sys/ucred.h>: `SOL_LOCAL` 0, `LOCAL_PEERCRED` 1 and
# `struct xucred` (u_int cr_version; uid_t cr_uid; short cr_ngroups;
# gid_t cr_groups[16]); the socket module may not export the constants.
DARWIN_SOL_LOCAL = getattr(socket, "SOL_LOCAL", 0)
DARWIN_LOCAL_PEERCRED = getattr(socket, "LOCAL_PEERCRED", 1)
XUCRED_FORMAT = "IIh16I"
XUCRED_VERSION = 0


def _linux_peer_uid(conn):
    raw = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED,
                          struct.calcsize(UCRED_FORMAT))
    return struct.unpack(UCRED_FORMAT, raw)[1]


def _darwin_peer_uid(conn):
    raw = conn.getsockopt(DARWIN_SOL_LOCAL, DARWIN_LOCAL_PEERCRED,
                          struct.calcsize(XUCRED_FORMAT))
    version, uid = struct.unpack_from("II", raw)
    if version != XUCRED_VERSION:
        raise OSError("unsupported xucred version %d" % version)
    return uid


def peer_uid_reader(platform=None):
    """Peer UID lookup of a connected Unix socket for the platform, or None."""
    platform = sys.platform if platform is None else platform
    if platform.startswith("linux"):
        return _linux_peer_uid
    if platform == "darwin":
        return _darwin_peer_uid
    return None


def _read_line(conn):
    """Return the request line, or None when it exceeds MAX_REQUEST_BYTES.

    An oversized line is drained up to its newline (or EOF) so the reply
    does not reset the client's connection mid-upload.
    """
    buf = b""
    size = 0
    oversized = False
    while True:
        chunk = conn.recv(65536)
        if not chunk:
            break
        end = chunk.find(b"\n")
        part = chunk if end < 0 else chunk[:end]
        size += len(part)
        if size > MAX_REQUEST_BYTES:
            oversized = True
            buf = b""
        elif not oversized:
            buf += part
        if end >= 0:
            break
    return None if oversized else buf


class CardPhase:
    """Map the card phases of one `run` call to the run tab, bell and focus.

    The focus follows the active side (`Broker._focus`): `waiting` shows
    `confirm` (with its bell) and brings the run window to the front;
    `running` shows `running` and hands over to `Broker.step_focus` with
    whether that `waiting` took the focus (run in front where agent and run
    share a place, else the agent back after its card); once the call returns
    `Broker.end_focus` brings the agent back where run held the shared place.
    Without any event within PHASE_GRACE the call is labelled `confirm` with
    its bell but takes no focus: an auto-confirmed step reports `running`
    only once `run` has started, which a heavily loaded host can still delay
    past the grace period. A call without any event never moves the focus.
    """

    def __init__(self, broker):
        self._broker = broker
        self._lock = threading.Lock()
        self._seen = False
        self._fronted = False
        self._timer = threading.Timer(PHASE_GRACE, self._fallback)
        self._timer.daemon = True

    def __enter__(self):
        self._timer.start()
        return self

    def __exit__(self, *exc):
        self._timer.cancel()
        self._timer.join()
        with self._lock:
            if self._seen:
                self._broker._focus(self._broker.end_focus)
        return False

    def report(self, phase, card):
        with self._lock:
            self._seen = True
            if phase == "waiting":
                self._wait(focus=True, card=card)
            elif phase == "running":
                self._broker._mark(WINDOW_RUN, "running")
                fronted, self._fronted = self._fronted, False
                self._broker._focus(lambda: self._broker.step_focus(fronted))

    def _fallback(self):
        with self._lock:
            if not self._seen:
                self._wait(focus=False)

    def _wait(self, focus, card=None):
        if card == "end":
            self._broker._pause_served()
        else:
            self._broker._pause_started()
        if focus:
            self._fronted = self._broker._focus(lambda: self._broker.select_window(WINDOW_RUN))
        self._broker._mark(WINDOW_RUN, "confirm")


class Broker:
    def __init__(self, session, token, sock_path, runcli, settings, work_dir,
                 select_window=None, allowed_uid=None, set_state=None, ring=None,
                 startup_attention=False, mark_pause=None, step_focus=None,
                 end_focus=None):
        self.session = session
        self.token = token
        self.sock_path = sock_path
        self.cli = runcli
        self.settings = settings
        self.work_dir = work_dir
        self.select_window = select_window or (lambda name: None)
        self.step_focus = step_focus or (lambda fronted: None)
        self.end_focus = end_focus or (lambda: None)
        self.set_state = set_state or (lambda window, state: None)
        self.ring = ring or (lambda window: None)
        self.mark_pause = mark_pause or (lambda on: None)
        self.startup_attention = startup_attention
        self._states = {}
        self.allowed_uid = os.getuid() if allowed_uid is None else allowed_uid
        self._peer_uid = None
        self._sock = None
        self._stop = threading.Event()
        self._reopened = False
        self._resumed = False
        self._waiting = False

    # -- socket lifecycle -------------------------------------------------
    def bind(self):
        reader = peer_uid_reader()
        if reader is None:
            raise RunError("peer UID check is not supported on platform %s" % sys.platform)
        self._peer_uid = reader
        parent = os.path.dirname(self.sock_path)
        if os.stat(parent).st_mode & 0o077:
            raise RunError("socket directory must be mode 0700")
        if os.path.exists(self.sock_path):
            os.unlink(self.sock_path)
        old = os.umask(0o177)
        try:
            self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self._sock.bind(self.sock_path)
        finally:
            os.umask(old)
        os.chmod(self.sock_path, 0o600)
        self._sock.listen(4)
        self._reset_auto()
        self._wait_end()
        self._pause_served()
        self._sock.settimeout(0.2)
        if self.startup_attention:
            self._mark(WINDOW_PI, "confirm")

    def serve_forever(self):
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with conn:
                self._handle(conn)

    def shutdown(self):
        self._stop.set()

    def close(self):
        self._stop.set()
        if self._sock:
            self._sock.close()
        if os.path.exists(self.sock_path):
            os.unlink(self.sock_path)

    # -- request handling -------------------------------------------------
    def _reply(self, conn, doc):
        try:
            conn.settimeout(None)
            conn.sendall(json.dumps(doc).encode("utf-8") + b"\n")
        except OSError:
            pass

    def _fail(self, conn, message):
        self._reply(conn, {"ok": False, "error": message})

    def _handle(self, conn):
        # The request is drained before any reply, even for a forbidden peer:
        # closing first races the client's write (EPIPE) and closing with
        # unread data resets the client, so it could miss the rejection.
        # A forbidden peer's request is read but never parsed; a failed peer
        # lookup rejects the connection (fail-closed) and the broker goes on.
        try:
            uid = self._peer_uid(conn)
        except (OSError, struct.error):
            uid = None
        forbidden = uid != self.allowed_uid
        try:
            conn.settimeout(READ_TIMEOUT)
            raw = _read_line(conn)
        except OSError:
            return
        if forbidden:
            return self._fail(conn, "forbidden peer")
        if raw is None:
            return self._fail(conn, "request too large")
        try:
            doc = json.loads(raw.decode("utf-8"))
        except ValueError:
            doc = None
        token = doc.get("token") if isinstance(doc, dict) else None
        if not isinstance(token, str) or not hmac.compare_digest(
                token.encode("utf-8"), self.token.encode("utf-8")):
            return self._fail(conn, "unauthorized")
        action = None
        try:
            request = parse_request(raw, self.session)
            action = request["action"]
            if action != "state":
                # A request clears `reply` and the startup label; the model keeps working.
                if self._states.get(WINDOW_PI, "") != "working":
                    self._mark(WINDOW_PI, "")
                self._wait_begin(restart=True)
            if action == "run":
                self._mark(WINDOW_RUN, "running")
                try:
                    result = self.run_step(request)
                finally:
                    self._mark(WINDOW_RUN, "")
            elif action == "state":
                result = self.notify_state(request)
            elif action == "resume":
                result = self.resume()
            else:
                result = self.finish(request)
        except (ProtocolError, RunError) as exc:
            result = {"ok": False, "error": str(exc)}
        except Exception:
            result = {"ok": False, "error": "internal error"}
        if action not in (None, "state"):
            # The result goes to the agent: the model works again. The clock
            # stops before the reply so a caller holding it never sees it.
            self._wait_end()
        self._reply(conn, result)

    # -- display state ----------------------------------------------------
    def _mark(self, window, state):
        """Show `state` on a window tab (empty clears) and ring its bell once."""
        if self._states.get(window, "") == state:
            return
        self._states[window] = state
        self.set_state(window, state)
        key = BELL_KEYS.get(state)
        if key and self.settings[key] == "on":
            self.ring(window)

    def _focus(self, send):
        """Call `send` (a focus switch) while focus is auto and the lock is off.

        Called only when the active side changes: a waiting card or a running
        step (run), the end of the call or a reply (agent). A focus lock
        (`ctl set lock`) keeps the operator's view: no switch, no scroll.
        Return whether the switch was sent.
        """
        hold_dir = self._hold_dir()
        if (effective_settings(self.settings, hold_dir)["focus"] == "auto"
                and read_lock(hold_dir) is None):
            send()
            return True
        return False

    def notify_state(self, request):
        """Show `working` or `reply` on the agent (`idle` clears the label).

        Entering `reply` brings the agent to the front and starts the clock;
        `working` and `idle` stop it and never ring or take the focus.
        """
        state = request["state"]
        reply = state == "reply"
        entering = reply and self._states.get(WINDOW_PI, "") != "reply"
        self._mark(WINDOW_PI, "" if state == "idle" else state)
        if entering:
            self._focus(lambda: self.select_window(WINDOW_PI))
        if reply:
            self._wait_begin(restart=False)
        else:
            self._wait_end()
        return {"ok": True}

    def _wait_begin(self, restart):
        """Start the status clock: the model answered and the agent waits.

        A step request restarts it; a repeated `reply` keeps the running one.
        The clock is display only, so a write failure is ignored.
        """
        if not restart and self._waiting:
            return
        self._waiting = True
        try:
            write_wait(self._hold_dir(), time.time())
        except OSError:
            pass

    def _wait_end(self):
        """Stop the status clock: the next model request went out."""
        self._waiting = False
        try:
            clear_wait(self._hold_dir())
        except OSError:
            pass

    # -- actions ----------------------------------------------------------
    def _cap(self, text):
        return cap_text(text or "", self.settings["tool_result_max_bytes"])

    def _hold_dir(self):
        return os.path.dirname(self.cli.hold_file)

    def _auto_limit(self):
        """Step limit; 0 unless an auto-confirm setting is active."""
        s = effective_settings(self.settings, self._hold_dir())
        if s["auto_start"] != "off" or s["auto_allow"] or s["auto_end_bytes"] > 0:
            return s["auto_max_steps"]
        return 0

    def _reset_auto(self):
        """Start from zero: no counter and no limit-caused sticky hold."""
        hold_dir = self._hold_dir()
        if os.path.exists(limit_path(hold_dir)) and os.path.exists(sticky_path(hold_dir)):
            os.unlink(sticky_path(hold_dir))
        clear_auto(hold_dir)
        limit = self._auto_limit()
        if limit:
            write_auto(hold_dir, 0, limit)

    def _count_step(self):
        """Count a step starting without any hold; return the limit or 0."""
        limit = self._auto_limit()
        if not limit:
            return 0
        hold_dir = self._hold_dir()
        auto = read_auto(hold_dir)
        count = auto[0] if auto else 0
        if os.path.exists(sticky_path(hold_dir)):
            return limit
        count = 0 if os.path.exists(self.cli.hold_file) else count + 1
        write_auto(hold_dir, count, limit)
        return limit

    def _limit_check(self, limit):
        """After a counted step: switch the sticky hold on when the limit is reached."""
        hold_dir = self._hold_dir()
        auto = read_auto(hold_dir)
        if limit and auto and auto[0] >= limit and not os.path.exists(sticky_path(hold_dir)):
            touch(limit_path(hold_dir))
            touch(sticky_path(hold_dir))

    def _hold_prepare(self):
        sticky = sticky_path(os.path.dirname(self.cli.hold_file))
        if os.path.exists(sticky):
            open(self.cli.hold_file, "a").close()

    def _hold_release(self):
        sticky = sticky_path(os.path.dirname(self.cli.hold_file))
        if not os.path.exists(sticky) and os.path.exists(self.cli.hold_file):
            os.unlink(self.cli.hold_file)
        self._pause_served()

    def _pause_started(self):
        """A card before the end card waits: mark a pending request as served.

        The request and its hint stay for the end card of the same step; a
        `ctl hold` from now on no longer cancels it. A marker already removed
        (a cancel raced the card) is not recreated: the existence check and
        the swap run under `pause_lock`, which `ctl hold` holds while it
        reads and removes the marker. The new content is swapped in with
        `os.replace`, so any reader sees either the old or the served marker,
        never a truncated one.
        """
        hold_dir = self._hold_dir()
        marker = pause_path(hold_dir)
        with pause_lock(hold_dir):
            if not os.path.exists(marker):
                return
            fd, tmp = tempfile.mkstemp(prefix=".pause-", dir=hold_dir)
            try:
                with os.fdopen(fd, "w", encoding="ascii") as handle:
                    handle.write(PAUSE_SERVED)
                os.replace(tmp, marker)
            except BaseException:
                os.unlink(tmp)
                raise

    def _pause_served(self):
        """The end card of a paused step waits or the step ended: drop the request.

        Only the request marker and the hint highlight go; the hold file
        stays until `_hold_release`, so the rest of the step is held as before.
        The removal and the hint update run under `pause_lock`, so a
        concurrent `ctl hold` cannot apply its hint out of order with them.
        A marker already gone leaves the hint untouched.
        """
        hold_dir = self._hold_dir()
        with pause_lock(hold_dir):
            try:
                os.unlink(pause_path(hold_dir))
            except FileNotFoundError:
                return
            self.mark_pause(False)

    def run_step(self, request):
        tmp = tempfile.mkdtemp(prefix="step-", dir=self.work_dir)
        try:
            reasoning_file = None
            if request["reasoning"]:
                reasoning_file = os.path.join(tmp, "reasoning.txt")
                with open(reasoning_file, "w", encoding="utf-8") as handle:
                    handle.write(request["reasoning"])
            try:
                proposal = self._propose(request, reasoning_file)
            except ReopenDeclined as exc:
                return {"ok": True, "outcome": "not-run", "step": "",
                        "output": self._cap("NOT RUN: %s; no step was proposed" % exc),
                        "prompt": None}
            self._clear_done()
            step = str(proposal.get("step") or "")
            sha = str(proposal.get("proposed_sha256") or "")
            if not step or not sha:
                raise RunError("run returned an incomplete proposal")
            ref = step if "/" in step else "%s/%s" % (self.session, step)
            return self._execute_step(ref, sha, request["fix_target"], request["script"],
                                      tmp)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _execute_step(self, ref, sha, fix_target, script, tmp):
        """Run a proposed step on the TTY (its card asks the operator); build the reply."""
        doc = self._interactive(ref, sha, os.path.join(tmp, "result.json"), fix_target,
                                script)
        if doc is None:
            rejected = self._reject(ref)
            return {"ok": True, "outcome": "not-run", "step": ref,
                    "output": self._cap(rejected.get("tool_result")
                                        or "[%s] NOT RUN: %s" % (ref, NOT_RUN_NOTE)),
                    "prompt": None}
        prompt = doc.get("prompt")
        real = str(doc.get("step") or "") or ref
        if "/" not in real:
            real = "%s/%s" % (self.session, real)
        return {"ok": True, "outcome": str(doc.get("outcome") or ""), "step": real,
                "output": self._cap(str(doc.get("output") or "")),
                "prompt": self._cap(prompt) if isinstance(prompt, str) and prompt else None}

    def resume(self):
        """Re-issue the pending proposed step of a bound session, once per launch.

        The step keeps its number, script, and proposed hash, so its card is
        shown again; without a pending step nothing runs and the reply has an
        empty `step`.
        """
        if self._resumed:
            return dict(NOTHING_PENDING)
        self._resumed = True
        try:
            entry = pending_step(self.cli.steps(self.session))
        except RunError:
            return dict(NOTHING_PENDING)
        if entry is None:
            return dict(NOTHING_PENDING)
        ref = "%s/%s" % (self.session, entry["step"])
        sha = entry.get("proposed_sha256")
        if not isinstance(sha, str) or not sha:
            raise RunError("pending step %s has no proposed hash" % ref)
        fix = entry.get("fix_target")
        fix = (fix if "/" in fix else "%s/%s" % (self.session, fix)) \
            if isinstance(fix, str) and fix else None
        script = self.cli.show(ref, "script")
        self._mark(WINDOW_RUN, "running")
        tmp = tempfile.mkdtemp(prefix="step-", dir=self.work_dir)
        try:
            return self._execute_step(ref, sha, fix, script, tmp)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
            self._mark(WINDOW_RUN, "")

    def _propose(self, request, reasoning_file):
        """Propose a step; reopen a completed session once and retry once."""
        args = (self.session, request["script"], request["fix_target"], reasoning_file)
        try:
            return self.cli.propose(*args)
        except RunError as exc:
            if exc.code != "session_completed" or self._reopened:
                raise
        self._reopen()
        return self.cli.propose(*args)

    def _reopen(self):
        self._hold_prepare()
        try:
            with CardPhase(self) as phase:
                self.cli.reopen(self.session, on_phase=phase.report)
        finally:
            self._mark(WINDOW_RUN, "running")
            self._hold_release()
        self._reopened = True

    def _interactive(self, ref, sha, path, fix_target, script):
        limit = self._count_step()
        self._hold_prepare()
        try:
            label = "--fix %s" % fix_target if fix_target else ref
            print_script(script, label, python=bool(fix_target))
            with CardPhase(self) as phase:
                self.cli.execute(ref, sha, path, bool(fix_target),
                                 on_start=self._step_started, on_phase=phase.report)
        finally:
            clear_step_pid(self._hold_dir())
            self._mark(WINDOW_RUN, "running")
            self._hold_release()
            self._limit_check(limit)
        try:
            with open(path, encoding="utf-8") as handle:
                doc = json.load(handle)
        except (OSError, ValueError):
            return None
        return doc if isinstance(doc, dict) else None

    def _step_started(self, pid):
        """Record the step's `run` child for `ctl interrupt`; a failure only disables it."""
        try:
            write_step_pid(self._hold_dir(), pid)
        except OSError:
            pass

    def _reject(self, ref):
        try:
            return self.cli.reject(ref, NOT_RUN_NOTE)
        except RunError:
            return {}

    def _clear_done(self):
        try:
            os.unlink(done_path(self.work_dir))
        except FileNotFoundError:
            pass

    def finish(self, request):
        report_file = None
        tmp = tempfile.mkdtemp(prefix="done-", dir=self.work_dir)
        try:
            if request["report"]:
                report_file = os.path.join(tmp, "report.md")
                with open(report_file, "w", encoding="utf-8") as handle:
                    handle.write(request["report"])
            self.cli.done(self.session, request["note"], report_file)
            open(done_path(self.work_dir), "w").close()
            self._reopened = False
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return {"ok": True}
