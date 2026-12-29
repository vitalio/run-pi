"""Socket request validation and text sanitizing (no I/O)."""
import json
import re

MAX_REQUEST_BYTES = 2 * 1024 * 1024
MAX_SCRIPT_BYTES = 1024 * 1024
MAX_REASONING_BYTES = 8192
MAX_NOTE_BYTES = 4096
MAX_REPORT_BYTES = 256 * 1024

# Display states the agent side may report (never settings): the model works,
# waits for a reply, or no label (session start).
STATES = ("working", "reply", "idle")

ALLOWED_KEYS = {
    "run": frozenset({"action", "token", "script", "fix_target", "reasoning"}),
    "done": frozenset({"action", "token", "note", "report"}),
    "state": frozenset({"action", "token", "state"}),
    "resume": frozenset({"action", "token"}),
}

_ANSI_RE = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]"              # CSI
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?"  # OSC
    r"|\x1b[@-Z\\-_]")                      # other two-byte escapes
_CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
_STEP_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


class ProtocolError(Exception):
    """Invalid request; the message is safe to return to the client."""


def sanitize_text(text, max_bytes):
    """Strip ANSI and control characters (keep newline and tab) and cap size."""
    text = _ANSI_RE.sub("", text).replace("\r\n", "\n")
    text = _CTRL_RE.sub("", text)
    return cap_text(text, max_bytes, marker="").strip()


def cap_text(text, max_bytes, marker="\n[output truncated]"):
    """Cap text to `max_bytes` UTF-8 bytes (marker included) on a char boundary."""
    data = text.encode("utf-8")
    if len(data) <= max_bytes:
        return text
    room = max(0, max_bytes - len(marker.encode("utf-8")))
    head = data[:room].decode("utf-8", errors="ignore")
    return head + marker if room else marker.encode("utf-8")[:max_bytes].decode(
        "utf-8", errors="ignore")


def _string(request, key, limit, required=False, nul_ok=False):
    value = request.get(key)
    if value is None:
        if required:
            raise ProtocolError("missing field '%s'" % key)
        return None
    if not isinstance(value, str):
        raise ProtocolError("field '%s' must be a string" % key)
    if len(value.encode("utf-8", errors="replace")) > limit:
        raise ProtocolError("field '%s' is too large" % key)
    if "\0" in value and not nul_ok:
        raise ProtocolError("field '%s' contains NUL" % key)
    return value


def normalize_fix_target(value, session):
    """Return '<session>/<step>' or raise when it points at another session."""
    head, sep, step = value.partition("/")
    if not sep:
        head, step = session, value
    if head != session:
        raise ProtocolError("fix_target belongs to another session")
    if not _STEP_NAME_RE.match(step) or ".." in step:
        raise ProtocolError("invalid fix_target")
    return "%s/%s" % (session, step)


def parse_request(raw, session):
    """Parse one request line into a validated dict; raise ProtocolError."""
    if len(raw) > MAX_REQUEST_BYTES:
        raise ProtocolError("request too large")
    try:
        request = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ProtocolError("invalid JSON")
    if not isinstance(request, dict):
        raise ProtocolError("request must be an object")
    action = request.get("action")
    if not isinstance(action, str) or action not in ALLOWED_KEYS:
        raise ProtocolError("unknown action")
    extra = sorted(set(request) - ALLOWED_KEYS[action])
    if extra:
        raise ProtocolError("forbidden field: %s" % ", ".join(
            repr(k)[:40] for k in extra[:3]))
    out = {"action": action}
    if action == "run":
        script = _string(request, "script", MAX_SCRIPT_BYTES, required=True)
        if not script.strip():
            raise ProtocolError("empty script")
        out["script"] = script
        fix = _string(request, "fix_target", 256)
        out["fix_target"] = normalize_fix_target(fix, session) if fix else None
        reasoning = _string(request, "reasoning", MAX_REQUEST_BYTES, nul_ok=True)
        out["reasoning"] = sanitize_text(reasoning, MAX_REASONING_BYTES) if reasoning else ""
    elif action == "state":
        value = request.get("state")
        if not isinstance(value, str) or value not in STATES:
            raise ProtocolError("invalid state")
        out["state"] = value
    elif action == "done":
        note = _string(request, "note", MAX_NOTE_BYTES) or ""
        report = _string(request, "report", MAX_REPORT_BYTES) or ""
        out["note"] = sanitize_text(note, MAX_NOTE_BYTES)
        out["report"] = report
    return out
