### 🎯 [NEXT] F21: Continue a completed session when it is bound with -s

> - **Note:** changes requested: reopen tests are placed after the __main__ guard

Problem: the README says `-s SESSION` binds an existing session that may be active, completed, or archived, and `auto_reopen` is documented as confirming the reopen. The broker, however, obtains every step with `run --propose --json --session S`, and for a completed session that command exits with code 2 and `{"error": {"code": "session_completed"}}` (for an archived session it first unpacks the archive and then fails the same way). No code path in the launcher reopens the session, so the first tool call in a bound completed session fails and the session cannot be continued.

Impact: continuing a finished session after a follow-up request, the documented use of `-s`, does not work; an archived session is left unpacked after the failed attempt.

External prerequisite (run-block F183) is delivered: `run --reopen SESSION [-y] (--json | --json-out PATH)` unpacks an archived session, clears the completed mark, asks unless `-y`, `--headless` or `RUN_BLOCK_AUTO_CONFIRM_REOPEN` is on, and reports `reopened` or an error code `declined` / `not_found` / `usage` / `session_cancelled` (there is no `not_completed` code; verify the exact envelope and the behavior for an already active session against `run --help` and a real call before coding). Session state stays owned by run-block; run-pi must not touch session files or marker layout.

Changes (`src/runcli.py`, `src/broker.py`, `docs/adr/0001-architecture.md`, `README.md`, `tests/helpers.py`):
- `RunCli.reopen(session)` runs `run --reopen SESSION --json-out PATH` like `RunCli.execute` (inherited TTY because the question needs a real TTY, result read from the `--json-out` file, not captured stdout), with the env from `build_env`. It returns normally on `reopened`, raises a distinct error for `declined`, and a generic error for other codes.
- `Broker.run_step` reopens at most once per bound session, only after `propose` fails with `session_completed`, then retries the proposal once. The broker selects the `1:run` window around the reopen and honors a hold, as for execute. A declined reopen returns an `outcome: not-run` result with a clear message and no step is proposed.
- Update the ADR reopen paragraph (currently describing `-y` and `auto_reopen` mapping) and README `-s` / `auto_reopen` text to describe the explicit reopen.

Acceptance criteria:
- Tests (extend `FAKE_RUN` in `tests/helpers.py`) bind a completed session and an archived one, send a tool call, and get the output of the new step, not an error and not an older step.
- Tests cover `auto_reopen` on and off (env passed to `run`) and the declined case (not-run result, no proposal made).
- An already active session never calls reopen.
- `python3 build.py --check` and the test suite pass.

- Review (e30a4de — changes requested):
  Delivered & verified: `RunCli.reopen`, `Broker._propose`/`_reopen` (once per completed state, retry once, hold and window handling), declined -> not-run, ADR and README text, `FAKE_RUN` extensions; 166 tests pass, `build.py --check` ok, denylist scan clean.
  To fix:
  1. `tests/test_broker.py`: `BrokerReopenTest` is defined after the `if __name__ == "__main__": unittest.main()` guard, so running the file directly skips it. Move the class above the guard (the guard stays last in the file); the full suite must still pass.
