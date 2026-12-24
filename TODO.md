### ⏸️ [HOLD] F21: Continue a completed session when it is bound with -s

> - **Note:** Waiting for run-block F183 (run --reopen)

Problem: the README says `-s SESSION` binds an existing session that may be active, completed, or archived, and `auto_reopen` is documented as confirming the reopen. The broker, however, obtains every step with `run --propose --json --session S`, and for a completed session that command exits with code 2 and `{"error": {"code": "session_completed"}}` (for an archived session it first unpacks the archive and then fails the same way). No code path in the launcher reopens the session, so the first tool call in a bound completed session fails and the session cannot be continued.

Impact: continuing a finished session after a follow-up request, the documented use of `-s`, does not work; an archived session is left unpacked after the failed attempt.

External prerequisite (run-block repository, not tracked here): the run CLI has no explicit reopen command today; reopening happens only when an already proposed step is executed, which `--propose` prevents. Required contract: `run --reopen SESSION --json` that unpacks an archived session, clears the completed state, asks `Reopen session?` unless `RUN_BLOCK_AUTO_CONFIRM_REOPEN` is on, and prints one JSON envelope (ok; error codes `declined` and `not_completed`). Session state stays owned by run-block; run-pi must not touch session files or marker layout.

Changes (`src/runcli.py`, `src/broker.py`, `docs/adr/0001-architecture.md`, `README.md`):
- `RunCli.reopen(session)` wraps `run --reopen --json`, returning normally on ok and raising a distinct error for `declined`.
- `Broker.run_step` reopens at most once per bound session before the first `propose` when the session is completed (detected via the `session_completed` error code, then retry the proposal once). A declined reopen returns an `outcome: not-run` result with a clear message and no step is proposed.
- Update the ADR reopen paragraph and README `-s` / `auto_reopen` text to describe the explicit reopen.

Acceptance criteria:
- Tests (extend `FAKE_RUN` in `tests/helpers.py`) bind a completed session and an archived one, send a tool call, and get the output of the new step, not an error and not an older step.
- Tests cover `auto_reopen` on and off (env passed to `run`) and the declined case (not-run result, no proposal made).
- An already active session never calls reopen.
- `python3 build.py --check` and the test suite pass.

External prerequisite id: `F183` in the run-block repository (`run --reopen SESSION --json-out PATH`). The reopen question needs a real TTY, so `RunCli.reopen` must run like `RunCli.execute` (inherited TTY, result read from the `--json-out` file, not captured stdout) and the broker selects the `1:run` window around it, honoring a hold.
