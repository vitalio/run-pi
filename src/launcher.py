"""Launcher: private dirs, env contract, extensions, tmux windows, pane broker."""
import contextlib
import fcntl
import json
import os
import pwd
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import sys

from broker import Broker  # build: local
from replay import replay_log  # build: local
from runcli import RunCli, RunError, clear_options, done_path, hold_path  # build: local
from tmuxctl import Tmux, TmuxError, hint_line, panes_from, resolve_layout  # build: local

EXT_SOURCE = None  # build: ext-source
EXT_NAME = "run_tool.js"
SESSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
MAX_SOCKET_PATH = 100
CONTRACT_KEYS = (
    "RUN_PI_SESSION", "RUN_PI_RO_DIR", "RUN_PI_RW_DIR", "RUN_PI_SOCKET",
    "RUN_PI_SYSTEM_FILE", "RUN_PI_USER_FILE", "RUN_PI_EXT_FILE", "RUN_PI_EXTENSIONS",
    "RUN_PI_MODEL", "RUN_PI_THINKING", "RUN_PI_SESSION_DIR", "RUN_PI_RESUME")
# Placeholder pane ids shown by --dry-run for the split layout (real ids exist only at launch).
DRY_PANES = {"agent": "<agent-pane>", "run": "<run-pane>"}
DRY_SHELL_PANE = {"shell": "<shell-pane>"}


class LauncherError(Exception):
    """Launch failed; the message is short and safe to print."""


def ext_source():
    if EXT_SOURCE is not None:
        return EXT_SOURCE
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ext", EXT_NAME)
    with open(path, encoding="utf-8") as handle:
        return handle.read()


class Layout:
    """Host paths for one session (computed only; nothing is created here)."""

    def __init__(self, settings, session):
        if not SESSION_RE.match(session):
            raise LauncherError("invalid session name %r" % session[:40])
        self.session = session
        self.base = os.path.join(os.path.abspath(settings["state_dir"]), session)
        self.ro = os.path.join(self.base, "ro")
        self.rw = os.path.join(self.base, "rw")
        self.hold = os.path.join(self.base, "hold")
        self.work = os.path.join(self.base, "work")
        self.history = os.path.join(self.base, "pi")
        self.handoff = os.path.join(self.base, "serve.json")
        self.socket = os.path.join(self.rw, "run-pi.sock")
        self.system = os.path.join(self.ro, "system.md")
        self.user = os.path.join(self.ro, "user.md")
        self.bridge = os.path.join(self.ro, "bridge.json")
        self.ext_file = os.path.join(self.ro, EXT_NAME)
        self.ext_dir = os.path.join(self.ro, "ext")
        if len(self.socket.encode("utf-8")) > MAX_SOCKET_PATH:
            raise LauncherError("state directory path is too long for a socket; "
                                "set a shorter RUN_PI_STATE_DIR")

    def resume(self):
        try:
            return bool(os.listdir(self.history))
        except OSError:
            return False


def extension_sources(settings):
    """Return [(source, name-inside-RO/ext)] for configured extensions; validate them."""
    out = []
    for i, src in enumerate(settings["extensions"]):
        src = os.path.abspath(os.path.expanduser(src))
        if not os.path.isfile(src):
            raise LauncherError("extension not found: %s" % src)
        out.append((src, "%02d-%s" % (i + 1, os.path.basename(src))))
    return out


def env_contract(layout, settings, ext_names):
    env = {
        "RUN_PI_SESSION": layout.session,
        "RUN_PI_RO_DIR": layout.ro,
        "RUN_PI_RW_DIR": layout.rw,
        "RUN_PI_SOCKET": layout.socket,
        "RUN_PI_SYSTEM_FILE": layout.system,
        "RUN_PI_USER_FILE": layout.user,
        "RUN_PI_EXT_FILE": layout.ext_file,
        "RUN_PI_EXTENSIONS": "\n".join(os.path.join(layout.ext_dir, n) for n in ext_names),
        "RUN_PI_SESSION_DIR": layout.history,
        "RUN_PI_RESUME": "1" if layout.resume() else "0",
    }
    if settings["model"]:
        env["RUN_PI_MODEL"] = settings["model"]
    if settings["thinking"]:
        env["RUN_PI_THINKING"] = settings["thinking"]
    return env


def pi_argv(layout, settings, ext_names, pi_bin="pi"):
    """The default local runner: pi with only the run tool and configured extensions."""
    argv = [pi_bin, "--no-builtin-tools", "--no-extensions", "-e", layout.ext_file]
    for name in ext_names:
        argv += ["-e", os.path.join(layout.ext_dir, name)]
    argv += ["--system-prompt", layout.system]
    if settings["model"]:
        argv += ["--model", settings["model"]]
    if settings["thinking"]:
        argv += ["--thinking", settings["thinking"]]
    argv += ["--session-dir", layout.history]
    argv += ["--continue"] if layout.resume() else ["@" + layout.user]
    return argv


@contextlib.contextmanager
def session_lock(layout):
    """Hold an exclusive per-session lock; fail when another run-pi owns it."""
    _private_dir(layout.base)
    fd = os.open(os.path.join(layout.base, "lock"), os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise LauncherError("session %s is already running in another run-pi"
                                % layout.session)
        yield
    finally:
        os.close(fd)


def _private_dir(path):
    os.makedirs(path, exist_ok=True)
    os.chmod(path, 0o700)


def _write_private(path, data, mode):
    if isinstance(data, str):
        data = data.encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)


def prepare(layout, settings, runcli, token):
    """Create RO (0400 files), RW, and host-only dirs; write all launch files."""
    exts = extension_sources(settings)
    system = runcli.show(layout.session, "system")
    user = runcli.show(layout.session, "user")
    _private_dir(layout.base)
    if os.path.isdir(layout.ro):
        shutil.rmtree(layout.ro)
    for path in (layout.ro, layout.ext_dir, layout.rw, layout.hold, layout.work,
                 layout.history):
        _private_dir(path)
    _write_private(layout.system, system, 0o400)
    _write_private(layout.user, user, 0o400)
    _write_private(layout.ext_file, ext_source(), 0o400)
    bridge = {
        "socket": os.path.relpath(layout.socket, layout.ro),
        "session": layout.session,
        "token": token,
    }
    _write_private(layout.bridge, json.dumps(bridge), 0o400)
    for src, name in exts:
        with open(src, "rb") as handle:
            _write_private(os.path.join(layout.ext_dir, name), handle.read(), 0o400)
    return [name for _, name in exts]


def _proc_tty_path():
    """Device path of the controlling terminal from /proc/self/stat, or None."""
    try:
        with open("/proc/self/stat", encoding="ascii") as handle:
            stat = handle.read()
        number = int(stat[stat.rindex(")") + 2:].split()[4])
    except (OSError, ValueError, IndexError):
        return None
    major = (number >> 8) & 0xfff
    minor = (number & 0xff) | ((number >> 12) & 0xfff00)
    if number > 0 and major == 136:
        return "/dev/pts/%d" % minor
    return None


def tty_path():
    """Real device path of the controlling terminal (never /dev/tty), or None."""
    for fd in (1, 2, 0):
        try:
            name = os.ttyname(fd)
        except OSError:
            continue
        if name != "/dev/tty":
            return name
    return _proc_tty_path()


def open_tty():
    """Open the controlling terminal read-write by its real device path.

    tmux draws through its stdin descriptor, so it must be writable too.
    """
    path = tty_path()
    if path is None:
        raise LauncherError("no controlling terminal: run-pi must be started from a terminal")
    try:
        return open(path, "r+b", buffering=0)
    except OSError as exc:
        raise LauncherError("cannot open terminal %s: %s" % (path, exc.strerror or exc))


def terminal_columns(tty):
    """Terminal width at launch (the attach terminal, else stdout), or None."""
    for fd in ([tty.fileno()] if tty is not None else []) + [1]:
        try:
            return os.get_terminal_size(fd).columns
        except OSError:
            continue
    return None


def _child_env(base, contract):
    env = {k: v for k, v in base.items() if k != "TMUX" and k not in CONTRACT_KEYS}
    env.update(contract)
    return env


def shell_argv(env):
    """argv of the operator login shell without the env contract.

    The shell window inherits the tmux server environment, which carries the
    contract (socket and session paths); `env -u` drops every contract key.
    """
    shell = env.get("SHELL")
    if not shell:
        try:
            shell = pwd.getpwuid(os.getuid()).pw_shell
        except KeyError:
            shell = None
    if not shell:
        raise LauncherError("cannot find the login shell for shell = on: set SHELL")
    return ["env"] + [x for key in CONTRACT_KEYS for x in ("-u", key)] + [shell, "-l"]


def resolve_bin(binary, env):
    """Absolute path of `binary` on the caller PATH in `env`; fail when it is missing.

    The windows get the same PATH, but their shell may change it in its startup
    files, so run-pi passes on the path resolved here instead of the name.
    """
    found = shutil.which(binary, path=env.get("PATH", os.defpath))
    if not found:
        raise LauncherError("cannot find executable: %s" % binary)
    return os.path.abspath(found)


def _format_plan(layout, contract, run_bin, runner, path, commands):
    lines = ["session: %s" % layout.session, "env:"]
    lines += ["  %s=%s" % (k, shlex.quote(contract[k]) if k != "RUN_PI_EXTENSIONS"
                           else shlex.quote(contract[k].replace("\n", ":")))
              for k in CONTRACT_KEYS if k in contract]
    lines += ["run: " + shlex.quote(run_bin), "runner: " + shlex.join(runner),
              "path: " + ("(unset)" if path is None else shlex.quote(path)), "tmux:"]
    lines += ["  " + shlex.join(c) for c in commands]
    return "\n".join(lines) + "\n"


def _clear_marker(layout):
    try:
        os.unlink(done_path(layout.work))
    except FileNotFoundError:
        pass


def _pack_completed(layout, runcli):
    """Pack the session with `run --clean` when it was closed with DONE."""
    if not os.path.exists(done_path(layout.work)):
        return
    _clear_marker(layout)
    try:
        runcli.clean(layout.session)
    except RunError as exc:
        print("run-pi: warning: cannot pack session %s: %s" % (layout.session, exc),
              file=sys.stderr)


def start_session(runcli, bundle, stdout=None, prompts=()):
    """Start a new run-block session; return (session name, open terminal).

    The one start step of `launch` and `start_only`: the terminal is opened
    before `run --start --confirm` shows its card and stays open for the
    caller; it is closed here when the start fails. `stdout` goes to `run`,
    `prompts` to `run --start` as `--prompt` texts.
    """
    tty = open_tty()
    try:
        return runcli.start(bundle, stdout=stdout, prompts=prompts), tty
    except BaseException:
        tty.close()
        raise


def start_only(settings, env, bundle, run_bin="run", prompts=()):
    """Start a new session as `launch` without a name does; open no tmux.

    The stdout of `run` goes to stderr, so the stdout of run-pi carries only
    the result (docs/adr/0004-start-only.md). Return the session name.
    """
    runcli = RunCli(settings, env, run_bin=resolve_bin(run_bin, env))
    sys.stderr.flush()
    session, tty = start_session(runcli, bundle, stdout=sys.stderr, prompts=prompts)
    tty.close()
    return session


def launch(settings, session, cmd, env, dry_run=False, run_bin="run", pi_bin="pi",
           tmux_bin="tmux", serve_argv=None, out=None, bundle=None, prompts=()):
    """Start both tmux windows and attach; return the exit code of the attach.

    Without a session name, a new run-block session is started first: from
    `bundle`, or a rule-only one when `bundle` is None (stdin is the terminal),
    with `prompts` passed to `run --start`; a bound session takes none.
    """
    out = out or sys.stdout
    if session is not None and prompts:
        raise LauncherError("--prompt cannot be combined with -s/--session")
    if session is None and dry_run:
        raise LauncherError("--dry-run needs -s SESSION")
    if not dry_run:
        resolve_bin(tmux_bin, env)
    run_bin = resolve_bin(run_bin, env)
    if cmd:
        cmd = [resolve_bin(cmd[0], env)] + list(cmd[1:])
    else:
        pi_bin = resolve_bin(pi_bin, env)
    runcli = RunCli(settings, env, run_bin=run_bin)
    if session is None:
        session, tty = start_session(runcli, bundle, prompts=prompts)
    elif not dry_run:
        tty = open_tty()
    else:
        tty = None
    try:
        return _launch_bound(settings, session, cmd, env, dry_run, run_bin, pi_bin,
                             tmux_bin, serve_argv, out, runcli, tty)
    finally:
        if tty is not None:
            tty.close()


def _launch_bound(settings, session, cmd, env, dry_run, run_bin, pi_bin, tmux_bin,
                  serve_argv, out, runcli, tty):
    layout = Layout(settings, session)
    ext_names = [n for _, n in extension_sources(settings)]
    contract = env_contract(layout, settings, ext_names)
    runner = list(cmd) if cmd else pi_argv(layout, settings, ext_names, pi_bin)
    serve = serve_argv or [sys.executable, os.path.abspath(sys.argv[0])]
    serve = list(serve) + ["--serve-pane", layout.handoff]
    tmux = Tmux(session, tmux_bin)
    kind = resolve_layout(settings, terminal_columns(tty))
    split = kind == "split"
    cwd = os.getcwd()
    ctl = ["env", "RUN_PI_STATE_DIR=" + os.path.abspath(settings["state_dir"])]
    ctl += list(serve_argv or [sys.executable, os.path.abspath(sys.argv[0])])
    ctl += ["ctl", "-s", session]
    shell = shell_argv(env) if settings["shell"] == "on" else None
    start = tmux.start_commands(runner, serve, cwd, settings["split_ratio"] if split else None,
                                shell, settings["label"])
    version, xclip = tmux.version(env), bool(shutil.which("xclip"))

    def finish(panes):
        """Commands after both panes exist; split bindings need the pane ids."""
        bound = Tmux(session, tmux_bin, panes)
        return (bound.key_commands(version) + bound.look_commands(settings, xclip)
                + bound.ui_commands(settings, ctl) + [bound.attach()])
    if dry_run:
        dry = dict(DRY_PANES, **(DRY_SHELL_PANE if shell else {}))
        out.write(_format_plan(layout, contract, run_bin, runner,
                               _child_env(env, contract).get("PATH"),
                               start + finish(dry if split else None)))
        return 0
    try:
        with session_lock(layout):
            return _run_locked(layout, settings, runcli, env, contract, (start, finish, split),
                               tmux, run_bin, tmux_bin, tty, wrapped=bool(cmd))
    except OSError as exc:
        raise LauncherError("cannot prepare %s: %s" % (layout.base, exc.strerror or exc))


def _run_locked(layout, settings, runcli, env, contract, plan, tmux, run_bin,
                tmux_bin, tty, wrapped=False):
    """Start tmux and attach; `plan` is (start commands, finish(panes), split).

    Menu and `ctl set` overrides of an earlier launch are cleared first.
    The handoff is written after the agent pane (and the shell pane) exist,
    so it can carry their pane ids; the broker in the run pane reads its own
    id from TMUX_PANE. The commands after the panes exist run as one tmux
    batch; attach stays a separate call on the terminal.
    """
    start, finish, split = plan
    token = secrets.token_hex(32)
    prepare(layout, settings, runcli, token)
    _clear_marker(layout)
    clear_options(layout.hold)
    handoff = {"settings": settings, "session": layout.session, "token": token,
               "tmux": tmux_bin, "run": run_bin, "wrapped": wrapped}
    if os.path.exists(layout.handoff):
        os.unlink(layout.handoff)
    child = _child_env(env, contract)
    try:
        try:
            # In split every command before the run pane prints a pane id: the
            # agent pane, then the shell pane with shell = on.
            heads = [tmux.execute(argv, child).strip() for argv in start[:-2]]
            handoff["agent_pane"] = heads[0] if split else None
            handoff["shell_pane"] = heads[1] if split and len(heads) > 1 else None
            _write_private(layout.handoff, json.dumps(handoff), 0o600)
            run = tmux.execute(start[-2], child).strip()
            tmux.execute(start[-1], child)
            commands = finish(panes_from(heads[0], run, *heads[1:]) if split else None)
            if len(commands) > 1:
                for argv in tmux.batches(commands[:-1]):
                    tmux.execute(argv, child)
        except TmuxError as exc:
            raise LauncherError(str(exc))
        return subprocess.run(commands[-1], env=child, stdin=tty).returncode
    finally:
        if os.path.exists(layout.handoff):
            os.unlink(layout.handoff)
        _pack_completed(layout, runcli)


def serve_pane(handoff_path, base_env):
    """Run the broker in the `run` window (inherits that pane's TTY for `run`)."""
    try:
        with open(handoff_path, encoding="utf-8") as handle:
            doc = json.load(handle)
        os.unlink(handoff_path)
        settings, session, token = doc["settings"], doc["session"], doc["token"]
        run_bin = doc["run"]
        layout = Layout(settings, session)
        agent = doc.get("agent_pane")
        panes = (panes_from(agent, base_env.get("TMUX_PANE", ""), doc.get("shell_pane"))
                 if agent else None)
    except (OSError, ValueError, KeyError, LauncherError, TmuxError):
        print("run-pi: error: cannot read launch state", file=sys.stderr)
        return 1
    tmux = Tmux(session, doc.get("tmux", "tmux"), panes)
    runcli = RunCli(settings, base_env, hold_file=hold_path(layout.hold),
                    run_bin=run_bin, card_frame=panes is not None)
    broker = Broker(session, token, layout.socket, runcli, settings, layout.work,
                    select_window=tmux.select, set_state=tmux.set_state, ring=tmux.ring,
                    startup_attention=bool(doc.get("wrapped")), mark_pause=tmux.mark_pause,
                    step_focus=tmux.step_focus, end_focus=tmux.end_focus)
    print(hint_line(settings, split=panes is not None), flush=True)
    try:
        broker.bind()
    except (OSError, RunError) as exc:
        print("run-pi: error: cannot start broker: %s" % exc, file=sys.stderr)
        return 1
    replay_log(runcli, session)
    for sig in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, lambda *_: broker.shutdown())
    # Ctrl+C in the pane and `ctl interrupt` belong to `run` and the step. A
    # no-op handler (not SIG_IGN, which `run` and the step would inherit)
    # keeps the broker serving.
    signal.signal(signal.SIGINT, lambda *_: None)
    try:
        broker.serve_forever()
    finally:
        broker.close()
    return 0
