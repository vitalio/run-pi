### 🔎 [REVIEW] F20: Attach with the real terminal device, not /dev/tty

> - **Note:** open_tty resolves the real terminal device path; pty attach test added

Problem: since the attach was changed to take its stdin from `open("/dev/tty")` (`open_tty()` in `run-pi`), starting the launcher with the bundle piped on stdin still fails right after the session card, now with `open terminal failed: can't use /dev/tty`. The terminal multiplexer client resolves the name of its stdin with `ttyname()` and rejects the literal name `/dev/tty`; a descriptor opened from `/dev/tty` always reports that name. The session was already started, so a stale session is left behind.

Verified: in a pseudo-terminal, `attach-session` with stdin opened from `/dev/tty` fails with the message above, while the same command with stdin opened from the real device path of the controlling terminal (for example `/dev/pts/22`, obtained with `os.ttyname()` of a terminal descriptor) attaches normally.

Expected: `open_tty()` opens the real device path of the controlling terminal. Take it from `os.ttyname()` of the first of stdout, stderr (and stdin) that is a terminal; when none is, resolve it from the controlling terminal number in `/proc/self/stat` (character device major 136 maps to `/dev/pts/<minor>`). When no controlling terminal can be resolved, fail before the session is started with a clear one-line error. Never hand the attach a descriptor whose `ttyname()` is `/dev/tty`.

Acceptance criteria:
- A test running the launcher in a real pseudo-terminal with the bundle piped on stdin and a real multiplexer binary (private socket, no network) shows the attach succeeds; it fails on a descriptor opened from `/dev/tty` and passes on the resolved device path.
- Unit tests cover the resolution order (stdout, stderr, stdin, then the controlling terminal number) and the early failure without a terminal.
- Existing tests keep passing; README keeps the terminal requirement note accurate.

---

### ⚪ [NEW] F21: Continue a completed session when it is bound with -s

Problem: the README says `-s SESSION` binds an existing session that may be active, completed, or archived, and the `auto_reopen` setting is documented as confirming the reopen. The broker, however, obtains every step with `run --propose --json --session S`, and for a completed session that command exits with code 2 and `{"error": {"code": "session_completed"}}` (for an archived session it first unpacks the archive and then fails the same way). No code path in the launcher reopens the session, so the first tool call in a bound completed session returns the error `run: session S is marked as completed` and the session cannot be continued.

Impact: continuing a finished session after a follow-up request, which is the documented use of `-s`, does not work; an archived session is left unpacked after the failed attempt.

Expected: when the bound session is completed, reopen it once before the first proposal according to `auto_reopen` (confirm interactively when `off`, silently when `on`), using the documented reopen mechanism of the run CLI, then propose and execute normally and return the result of the new step. A declined reopen returns a clear not-run result.

Acceptance criteria:
- A test binds a completed session (and an archived one), sends a tool call, and gets the output of the new step, not an error and not an older step.
- Tests cover `auto_reopen` on and off and the declined case.
