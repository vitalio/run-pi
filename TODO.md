### ⚪ [NEW] F21: Continue a completed session when it is bound with -s

Problem: the README says `-s SESSION` binds an existing session that may be active, completed, or archived, and the `auto_reopen` setting is documented as confirming the reopen. The broker, however, obtains every step with `run --propose --json --session S`, and for a completed session that command exits with code 2 and `{"error": {"code": "session_completed"}}` (for an archived session it first unpacks the archive and then fails the same way). No code path in the launcher reopens the session, so the first tool call in a bound completed session returns the error `run: session S is marked as completed` and the session cannot be continued.

Impact: continuing a finished session after a follow-up request, which is the documented use of `-s`, does not work; an archived session is left unpacked after the failed attempt.

Expected: when the bound session is completed, reopen it once before the first proposal according to `auto_reopen` (confirm interactively when `off`, silently when `on`), using the documented reopen mechanism of the run CLI, then propose and execute normally and return the result of the new step. A declined reopen returns a clear not-run result.

Acceptance criteria:
- A test binds a completed session (and an archived one), sends a tool call, and gets the output of the new step, not an error and not an older step.
- Tests cover `auto_reopen` on and off and the declined case.
