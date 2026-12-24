"""Self-update and uninstall of the installed single-file executable."""
import ast
import os
import re
import shutil
import sys
import tempfile
import urllib.request

from config import config_path, state_dir  # build: local

REPO = ""  # build: repo
EXIT_UPDATE_AVAILABLE = 10
_MARKER_RE = re.compile(r"^# run-pi-repo: (\S+)$", re.M)
_VERSION_LINE_RE = re.compile(r'^VERSION = "([^"]+)"$', re.M)
_HEAD = 400


class SelfError(Exception):
    """Update or uninstall cannot proceed."""


def read_marker(text):
    """Return the repository slug from the header marker, or None."""
    match = _MARKER_RE.search(text[:_HEAD])
    return match.group(1) if match else None


def default_url():
    return "https://raw.githubusercontent.com/%s/main/run-pi" % REPO


def own_target(path):
    """Return the real path of the installed executable after the marker check."""
    real = os.path.realpath(path)
    try:
        with open(real, encoding="utf-8") as handle:
            head = handle.read(_HEAD)
    except (OSError, UnicodeDecodeError) as exc:
        raise SelfError("cannot read %s: %s" % (real, getattr(exc, "strerror", None) or exc))
    if not REPO or read_marker(head) != REPO:
        raise SelfError("%s is not an installed run-pi (repository marker missing)" % real)
    return real


def fetch(url, opener):
    """Download and validate a run-pi script; return (text, version)."""
    try:
        with opener(url, timeout=30) as response:
            data = response.read()
    except (OSError, ValueError) as exc:
        raise SelfError("cannot download %s: %s" % (url, getattr(exc, "reason", None) or exc))
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise SelfError("downloaded file is not valid UTF-8")
    if read_marker(text) != REPO:
        raise SelfError("downloaded file lacks the '# run-pi-repo: %s' marker" % REPO)
    try:
        ast.parse(text)
    except SyntaxError as exc:
        raise SelfError("downloaded file is not valid Python: %s" % exc.msg)
    match = _VERSION_LINE_RE.search(text)
    if not match:
        raise SelfError("downloaded file has no version")
    return text, match.group(1)


def _replace_atomically(real, text):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(real), prefix=".run-pi.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(tmp, 0o755)
        os.replace(tmp, real)
    except OSError as exc:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise SelfError("cannot write %s: %s" % (real, exc.strerror or exc))


def update(target, version, env, check=False, force=False,
           opener=urllib.request.urlopen):
    """Check for or install a new version; return the process exit code."""
    real = own_target(target)
    remote_text, remote = fetch(env.get("RUN_PI_UPDATE_URL") or default_url(), opener)
    if check:
        if remote != version:
            print("update available: %s -> %s" % (version, remote))
            return EXIT_UPDATE_AVAILABLE
        print("run-pi %s is up to date" % version)
        return 0
    if remote == version and not force:
        print("run-pi %s is up to date" % version)
        return 0
    _replace_atomically(real, remote_text)
    print("run-pi updated: %s -> %s" % (version, remote))
    return 0


def uninstall(target, env, purge=False):
    """Remove the installed executable; with purge also state and config."""
    real = own_target(target)
    try:
        os.unlink(real)
        if os.path.islink(target):
            os.unlink(target)
    except OSError as exc:
        raise SelfError("cannot remove %s: %s" % (real, exc.strerror or exc))
    print("removed %s" % real)
    state = state_dir(env)
    config, _ = config_path(env)
    if not purge:
        print("kept state %s and config %s (use --purge to delete)" % (state, config))
        return 0
    try:
        if os.path.isdir(state):
            shutil.rmtree(state)
            print("removed %s" % state)
        if os.path.isfile(config):
            os.unlink(config)
            print("removed %s" % config)
            try:
                os.rmdir(os.path.dirname(config))
            except OSError:
                pass
    except OSError as exc:
        raise SelfError("cannot purge: %s" % (exc.strerror or exc))
    return 0


def self_main(ns, env, version, target=None):
    """Dispatch --update / --uninstall; return the exit code."""
    target = target or os.path.abspath(sys.argv[0])
    try:
        if ns.update:
            return update(target, version, env, check=ns.check, force=ns.force)
        return uninstall(target, env, purge=ns.purge)
    except SelfError as exc:
        print("run-pi: error: %s" % exc, file=sys.stderr)
        return 1
